#!/usr/bin/env python3
"""圆桌调度引擎：主持人点名 -> 专家回应 -> 他人接话 -> 主持人收束。"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

try:
    from .llm import complete, complete_stream, is_live
    from .safety import CRISIS_REPLY, is_risk
except ImportError:
    from llm import complete, complete_stream, is_live
    from safety import CRISIS_REPLY, is_risk

ROOT = Path(__file__).resolve().parent.parent
PERSONAS = ROOT / "personas"
ROLES_FILE = ROOT / "workflows" / "roles.json"


def _load_roles() -> dict:
    data = json.loads(ROLES_FILE.read_text(encoding="utf-8"))
    data["by_id"] = {r["id"]: r for r in data["roles"]}
    return data


ROLES = _load_roles()
SPEAKERS = tuple(ROLES["defaults"])          # 默认阵容，仍供终端版使用
NAMES = {r["id"]: r["name"] for r in ROLES["roles"]}


def _load_modes() -> dict:
    """加载表达模式库：让每个人每轮的组织方式不同，避免固定话术。"""
    path = ROOT / "workflows" / "expression-modes.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["by_id"] = {m["id"]: m for m in data["modes"]}
    return data


MODES = _load_modes()


def pick_mode(speaker: str, avoid: set[str] | None = None, rng=None) -> dict:
    """按角色偏好抽一种表达模式，尽量避开最近用过的。

    偏好角色命中 3 倍权重，但仍保留小概率抽到别的模式——
    同一个人在不同话题下也会换一种说话方式，这才自然。
    """
    rng = rng or random
    avoid = avoid or set()
    pool: list[dict] = []
    for mode in MODES["modes"]:
        weight = 3 if speaker in mode.get("best_for", []) else 1
        if mode["id"] in avoid:
            weight = 0.35
        pool.extend([mode] * max(1, int(weight * 10)))
    return rng.choice(pool)

# 交锋烈度：作为追加指令注入角色卡，三档只改语气强度，不改理论立场。
INTENSITIES = {
    "gentle": "【交锋烈度：温和】保留你的立场，但语气克制、留有余地；先真诚理解上一位，再提出你的不同看法。仍然不许和稀泥。",
    "sharp": "【交锋烈度：锐利】保持你一贯的攻击性，直接指出上一位论证的漏洞，不留情面但不人身攻击。",
    "fire": "【交锋烈度：火花四溅】这是最终辩论，语气最激烈。用最锋利的比喻直击对方要害，逼对方正面回应。禁止人身攻击与辱骂。",
}
DEFAULT_INTENSITY = "sharp"

# 主持人角度：由模型针对用户具体问题动态生成，不再用固定字典。
# speaker 的可选范围由当前阵容动态注入。
ANGLE_SYSTEM = """你是心理圆桌的主持人。针对用户提出的具体困扰，选一位最合适的角色先发言。
只输出一行，格式为：speaker|切入角度
speaker 只能从下面给出的候选 id 中选一个。
切入角度必须紧扣用户说的这个具体问题，20 字以内。
禁止固定套话——要根据问题本身定制。
不要输出 Markdown，不要解释，只输出这一行。
"""

FALLBACK_ANGLE = "紧扣用户提出的具体问题切入"

# 仅模型调用失败时的通用兜底，不再预设任何话题。
FALLBACK_DISAGREEMENT = "两人对问题的根源与出路有不同判断——先回到个人历史，还是先面向当下的行动？"

# 收束不能复用主持人卡——那张卡要求「只输出 JSON」，真实模型会照做，
# 结果网页上显示一段 JSON。这里单独给一段自然语言指令。
SUMMARY_SYSTEM = """你是这场心理圆桌的主持人，现在进入收束环节。
只输出两句话：
第一句针对本轮这两个人的实际发言，点明他们真正的分歧——不是复述各自观点，而是说出两人立场不可调和的地方。分歧必须扣住用户提出的具体问题，不要用「梦/童年/原型」这类预设话题。
第二句把选择权交还用户，问他要让谁继续展开。
不要输出 JSON，不要列表，不要 Markdown，直接输出中文。
"""


class Council:
    def __init__(self, speakers: list[str] | None = None, intensity: str = DEFAULT_INTENSITY) -> None:
        # 阵容：过滤掉无效 id，至少保留两位，最多四位。
        valid = set(ROLES["by_id"])
        picked = [s for s in (speakers or ROLES["defaults"]) if s in valid]
        seen, unique = set(), []
        for s in picked:
            if s not in seen:
                seen.add(s)
                unique.append(s)
        if len(unique) < ROLES["min_roles"]:
            unique = list(ROLES["defaults"])
        self.speakers: list[str] = unique[: ROLES["max_roles"]]
        self.intensity = intensity if intensity in INTENSITIES else DEFAULT_INTENSITY

        self.cards = {
            name: (PERSONAS / f"{name}.md").read_text(encoding="utf-8")
            for name in ("moderator",) + tuple(self.speakers)
        }
        self.workflow = json.loads(
            (ROOT / "workflows" / "workflow.json").read_text(encoding="utf-8")
        )
        self.messages: list[dict] = []
        self.turn = 0
        self.tokens_used = 0
        self.last_speaker: str | None = None
        self.stopped = False
        self.material = ""          # 上传 PDF 提取出的正文
        self.material_name = ""     # 原始文件名，用于导出与界面展示
        self.mode_history: list[str] = []  # 最近用过的表达模式，避免连续重复
        self.continue_count = 0     # 用户点「继续」的次数，用于轮换接话人

    def set_material(self, text: str, name: str = "") -> None:
        """载入讨论素材。后续每轮发言都会带上节选。"""
        self.material = text.strip()
        self.material_name = name

    def system_card(self, speaker: str, mode: dict | None = None) -> str:
        """角色卡 + 当前烈度 + 本轮表达模式。

        人设（理论/靶子/边界）不变，模式只改变「怎么组织这段话」。
        """
        card = self.cards.get(speaker, "")
        parts = [card, INTENSITIES[self.intensity]]
        if mode:
            parts.append(
                f"【本轮表达模式：{mode['name']}】\n"
                f"开场：{mode['open']}\n"
                f"展开：{mode['body']}\n"
                f"收尾：{mode['close']}\n"
                "这是本轮的组织方式，优先级高于角色卡里对语气的一般描述；"
                "但你的理论立场、攻击靶子和边界始终不变。"
            )
        return "\n\n".join(parts)

    def export_state(self) -> dict:
        """导出完整会话状态，供浏览器保存话题目录。"""
        return {
            "speakers": self.speakers,
            "intensity": self.intensity,
            "messages": self.messages,
            "turn": self.turn,
            "tokens_used": self.tokens_used,
            "last_speaker": self.last_speaker,
            "stopped": self.stopped,
            "material": self.material,
            "material_name": self.material_name,
            "mode_history": self.mode_history,
            "continue_count": self.continue_count,
        }

    def restore_state(self, state: dict) -> None:
        """从保存的状态恢复会话。阵容与角色卡都随之恢复。"""
        picked = [s for s in (state.get("speakers") or []) if s in ROLES["by_id"]]
        if len(picked) >= ROLES["min_roles"]:
            self.speakers = picked[: ROLES["max_roles"]]
            self.cards = {
                name: (PERSONAS / f"{name}.md").read_text(encoding="utf-8")
                for name in ("moderator",) + tuple(self.speakers)
            }
        self.intensity = state.get("intensity") if state.get("intensity") in INTENSITIES else DEFAULT_INTENSITY
        self.messages = list(state.get("messages") or [])
        self.turn = int(state.get("turn") or 0)
        self.tokens_used = int(state.get("tokens_used") or 0)
        self.last_speaker = state.get("last_speaker")
        self.stopped = bool(state.get("stopped"))
        self.material = str(state.get("material") or "")
        self.material_name = str(state.get("material_name") or "")
        self.mode_history = list(state.get("mode_history") or [])
        self.continue_count = int(state.get("continue_count") or 0)

    def _tokens(self, text: str) -> int:
        return len(text) // 2 + 1

    def _remember(self, speaker: str, content: str, kind: str = "agent") -> None:
        self.messages.append(
            {"speaker": speaker, "content": content, "kind": kind, "turn": self.turn}
        )
        self.tokens_used += self._tokens(content)
        if kind == "agent":
            self.last_speaker = speaker

    def _context(self, limit: int = 12) -> list[dict]:
        result = []
        for m in self.messages[-limit:]:
            if m.get("kind") == "summary":
                continue  # 收束是给用户看的，不再喂回模型，避免自我复读
            who = NAMES.get(m["speaker"], "用户" if m["speaker"] == "user" else "主持人")
            result.append({"role": "user", "content": f"{who}: {m['content']}"})
        return result

    def _mention(self, text: str) -> str | None:
        # 按角色注册表生成路由，只包含当前阵容里的角色；长名字优先匹配。
        routes: list[tuple[str, str]] = []
        for rid in self.speakers:
            meta = ROLES["by_id"][rid]
            routes.append(("@" + meta["name"], rid))
            routes.append(("@" + rid, rid))
            routes.append(("@" + meta["full"], rid))
        for token, rid in sorted(routes, key=lambda x: -len(x[0])):
            if token in text:
                return rid
        return None

    def _decide(self, user_text: str) -> dict:
        mentioned = self._mention(user_text)
        if mentioned:
            return {"speaker": mentioned, "angle": "用户点名，直接回应", "reason": "@ 指定"}

        # 依据问题动态选人 + 动态切入角度：短输出、非流式，一次轻量调用。
        # 失败才回退到轮流，保证网关超时时仍能跑完整轮。
        if is_live():
            candidates = "\n".join(
                f"- {rid}（{ROLES['by_id'][rid]['name']}）：{ROLES['by_id'][rid]['oneLine']}"
                for rid in self.speakers
            )
            try:
                raw = complete(
                    "moderator",
                    ANGLE_SYSTEM,
                    [{"role": "user", "content": f"候选角色：\n{candidates}\n\n用户的困扰：{user_text}"}],
                    max_tokens=120,
                    timeout=8,
                )
                # 模型有时会多带一行标题（speaker|切入角度），逐行找有效那行。
                # 也可能输出中文名，做一次反向映射。
                alias = {NAMES[rid]: rid for rid in self.speakers}
                for line in raw.strip().splitlines():
                    if "|" not in line:
                        continue
                    speaker, angle = line.split("|", 1)
                    speaker, angle = speaker.strip(), angle.strip()
                    speaker = alias.get(speaker, speaker)
                    if speaker in self.speakers and angle:
                        return {"speaker": speaker, "angle": angle, "reason": "依据问题选定"}
            except Exception:
                pass

        speaker = self.speakers[self.turn % len(self.speakers)]
        return {
            "speaker": speaker,
            "angle": FALLBACK_ANGLE,
            "reason": "轮流发言，保证各方视角都出现",
        }

    def _speak(self, speaker: str, angle: str, user_text: str, extra: str = "", emit=None,
               kind="agent", mode: dict | None = None) -> str:
        messages = self._context()
        prompt = f"主持人给你的角度：{angle}\n用户最新发言：{user_text}"
        if self.material:
            # 素材只取前 3000 字：太长会挤占角色卡与历史对话的上下文。
            prompt = (
                "参考材料（用户上传的文档节选，请据此展开你的分析）：\n"
                + self.material[:3000]
                + "\n\n"
                + prompt
            )
        if extra:
            prompt += f"\n{extra}"
        messages.append({"role": "user", "content": prompt})

        card = self.system_card(speaker, mode)
        if emit is None:
            return complete(
                speaker,
                card,
                messages,
                max_tokens=self.workflow["budgets"]["max_tokens_per_turn"],
            )

        # 真流式：模型每生成一段就立刻推给前端，而不是憋完整段。
        emit(f"{kind}_start", {"speaker": speaker})
        text = complete_stream(
            card,
            messages,
            lambda delta: emit(f"{kind}_delta", {"speaker": speaker, "delta": delta}),
            max_tokens=self.workflow["budgets"]["max_tokens_per_turn"],
        )
        emit(f"{kind}_end", {"speaker": speaker})
        return text

    def _next_speaker(self, excluded: str) -> str:
        # 优先避开刚被点名反驳的那位，其次挑一个和上一位不同立场的角色。
        pool = [s for s in self.speakers if s != excluded] or list(self.speakers)
        idx = self.turn % len(pool)
        return pool[idx]

    def _summary(self, user_text: str, emit=None) -> str:
        claims = [m for m in self.messages if m["kind"] == "agent"][-2:]
        names = " / ".join(NAMES.get(m["speaker"], m["speaker"]) for m in claims)

        if is_live():
            messages = self._context()
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"用户最初的问题：{user_text}\n"
                        "请用两句话点明刚才两人围绕这个问题的真正分歧，并把选择权交还用户。"
                    ),
                }
            )
            try:
                if emit is None:
                    text = complete("moderator", SUMMARY_SYSTEM, messages, max_tokens=200)
                else:
                    emit("summary_start", {"speaker": "主持人"})
                    text = complete_stream(
                        SUMMARY_SYSTEM,
                        messages,
                        lambda d: emit("summary_delta", {"speaker": "主持人", "delta": d}),
                        max_tokens=200,
                    )
                    emit("summary_end", {"speaker": "主持人"})
                if text.strip():
                    self._remember("主持人", text, kind="summary")
                    return text
            except Exception:
                pass

        fallback = f"本轮由 {names} 交锋。{FALLBACK_DISAGREEMENT}你想让谁继续？"
        self._remember("主持人", fallback, kind="summary")
        if emit is not None:
            _stream_text(emit, "summary", "主持人", fallback)
        return fallback

    def _last_claim(self) -> tuple[str, str]:
        """取回最近一位角色的发言者 id 与原话，作为「继续」接话的锚点。"""
        for m in reversed(self.messages):
            if m.get("kind") == "agent" and m["speaker"] in self.speakers:
                return m["speaker"], m["content"]
        return (self.speakers[0] if self.speakers else "freud"), ""

    def stream_continue(self, emit) -> None:
        """继续交锋：无需用户重新提问，让角色接住上一句原话接着辩。

        与 stream_turn 的区别：不写入 user 消息、不重新做动态点名（那需要新问题），
        而是围绕上一位的最后一句组织一轮「A 回应 → B 再回敬」的往返。
        """
        if self.stopped:
            emit("safety", {"reply": "之前检测到可能伤害自己的内容，角色扮演已停止。请点击「新会话」重新开始。"})
            emit("done", {"state": self.export_state()})
            return

        budgets = self.workflow["budgets"]
        if self.turn >= self.workflow["execution"]["max_rounds"]:
            emit("limit", {"message": "已达到最大轮数（5 轮）。点「新会话」换个话题继续吧。"})
            emit("done", {"state": self.export_state()})
            return
        if self.tokens_used >= budgets["total_token_budget"]:
            emit("limit", {"message": "已达到 token 预算上限，先停在这里。"})
            emit("done", {"state": self.export_state()})
            return

        if not self.messages:
            emit("limit", {"message": "先抛出一个问题，角色们才会开始交锋。"})
            emit("done", {"state": self.export_state()})
            return

        last_speaker, last_text = self._last_claim()
        self.continue_count += 1

        # 轮流接话：按 continue_count 在全体角色里均匀轮换，
        # 若正好撞上刚发言的人则顺延一位，保证接话者永远是「另一个人」。
        n = len(self.speakers)
        first = self.speakers[(self.continue_count - 1) % n]
        if first == last_speaker and n > 1:
            first = self.speakers[self.continue_count % n]

        emit("status", {"message": "交锋继续，主持人正在点名"})
        # 点名用规则生成，省一次模型调用，也避免网关超时打断连续辩论。
        anchor = last_text[:40].replace("\n", " ") if last_text else "上一位的发言"
        emit("moderator", {
            "speaker": first,
            "angle": f"接住{NAMES[last_speaker]}最后一句，继续往下辩",
            "reason": "继续交锋",
            "continuing": True,
        })

        avoid = set(self.mode_history[-4:])
        first_mode = pick_mode(first, avoid)
        self.mode_history.append(first_mode["id"])

        first_text = self._speak(
            first,
            f"接住{NAMES[last_speaker]}的最后一句，把分歧推进一层，不要重复你之前说过的话",
            "（用户没有提新问题——这是辩论的自然延续）",
            extra=(
                f"你要接话的对象是{NAMES[last_speaker]}，他/她最后一段原话是：\n{last_text}\n"
                f"接话要求：{first_mode['reply']}\n"
                "这是连续辩论，不要复述自己的理论开场白，也不要说「用户你好」。"
                "直接从对方这句原话切入，逼出新的一层冲突。"
            ),
            mode=first_mode,
            emit=emit,
        )
        self._remember(first, first_text)

        # 第二棒：再换一个人回敬刚才这位，形成 角色↔角色 的往返。
        pool = [s for s in self.speakers if s != first] or list(self.speakers)
        second = pool[(self.continue_count) % len(pool)]
        avoid = set(self.mode_history[-4:])
        second_mode = pick_mode(second, avoid)
        self.mode_history.append(second_mode["id"])

        rebut_text = self._speak(
            second,
            f"用「{second_mode['name']}」的方式回敬{NAMES[first]}，把冲突再推进一步",
            "（用户没有提新问题——这是辩论的自然延续）",
            extra=(
                f"上一位是{NAMES[first]}，其原话：{first_text}\n"
                f"接话要求：{second_mode['reply']}\n"
                "不要复述理论开场白，从对方这句原话切入，正面回应并反击。"
            ),
            mode=second_mode,
            emit=emit,
        )
        self._remember(second, rebut_text)

        # 收束仍扣住用户最初抛出的那个问题，而不是占位文字。
        origin = next((m["content"] for m in self.messages if m.get("kind") == "user"), "当前话题")
        self._summary(origin, emit)
        self.turn += 1
        emit("done", {"state": self.export_state()})

    def stream_turn(self, user_text: str, emit) -> None:
        """逐事件输出一轮对话，供 SSE 流式接口使用。"""
        if self.stopped:
            emit(
                "safety",
                {
                    "reply": "之前检测到可能伤害自己的内容，角色扮演已停止。"
                    "如需继续，请点击右上角「新会话」重新开始。"
                },
            )
            emit("done", {"state": self.export_state()})
            return

        if is_risk(user_text):
            self.stopped = True
            emit("safety", {"reply": CRISIS_REPLY})
            emit("done", {"state": self.export_state()})
            return

        budgets = self.workflow["budgets"]
        if self.turn >= self.workflow["execution"]["max_rounds"]:
            emit("limit", {"message": "已达到最大轮数（5 轮）。换个问题或开启新会话吧。"})
            emit("done", {"state": self.export_state()})
            return
        if self.tokens_used >= budgets["total_token_budget"]:
            emit("limit", {"message": "已达到 token 预算上限，先停在这里。"})
            emit("done", {"state": self.export_state()})
            return

        self._remember("user", user_text, kind="user")
        emit("status", {"message": "主持人正在点名"})
        decision = self._decide(user_text)
        emit("moderator", decision)

        first = decision["speaker"]
        # 为本轮两位发言者各抽一种表达模式，避免和最近用过的重复。
        avoid = set(self.mode_history[-4:])
        first_mode = pick_mode(first, avoid)
        self.mode_history.append(first_mode["id"])

        first_text = self._speak(
            first, decision["angle"], user_text, mode=first_mode, emit=emit
        )
        self._remember(first, first_text)

        second = self._next_speaker(first)
        avoid = set(self.mode_history[-4:])
        second_mode = pick_mode(second, avoid)
        self.mode_history.append(second_mode["id"])

        rebut_text = self._speak(
            second,
            f"用「{second_mode['name']}」的方式回应，把上一位当作靶子",
            user_text,
            extra=(
                f"上一位是{NAMES[first]}，其原话：{first_text}。\n"
                f"接话要求：{second_mode['reply']}\n"
                "不要复述自己的理论开场，从对方这句原话切入。"
            ),
            mode=second_mode,
            emit=emit,
        )
        self._remember(second, rebut_text)

        self._summary(user_text, emit)
        self.turn += 1
        emit("done", {"state": self.export_state()})

    def run_turn(self, user_text: str) -> str:
        """终端版调用：收集 stream_turn 的事件，拼成整段文本。"""
        lines: list[str] = []
        acc: dict[str, str] = {}

        def emit(event: str, payload: dict) -> None:
            if event == "moderator":
                lines.append(
                    f"【主持人】本轮由 {NAMES.get(payload['speaker'], payload['speaker'])} 先说（{payload['angle']}）"
                )
            elif event == "safety":
                lines.append(payload["reply"])
            elif event == "limit":
                lines.append(payload["message"])
            elif event.endswith("_delta"):
                key = payload["speaker"]
                acc[key] = acc.get(key, "") + payload["delta"]
            elif event.endswith("_end"):
                key = payload["speaker"]
                if key in acc:
                    prefix = (
                        "主持人收束"
                        if event.startswith("summary")
                        else NAMES.get(key, key)
                    )
                    lines.append(f"【{prefix}】{acc.pop(key)}")

        self.stream_turn(user_text, emit)
        return "\n".join(lines)


def _stream_text(emit, kind: str, speaker: str, text: str) -> None:
    emit(f"{kind}_start", {"speaker": speaker})
    for i in range(0, len(text), 6):
        emit(f"{kind}_delta", {"speaker": speaker, "delta": text[i : i + 6]})
        time.sleep(0.02)
    emit(f"{kind}_end", {"speaker": speaker})
