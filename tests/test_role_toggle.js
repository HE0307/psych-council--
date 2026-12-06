/**
 * 前端逻辑回归（无浏览器）：从 index.html 抽取 toggleRole / flashRoleHint，
 * mock 最小 DOM，验证取消勾选的边界行为与提示。
 */
const fs = require('fs');
const path = require('path');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');

// 抽取相关函数源码
function extract(name) {
  const re = new RegExp(`function ${name}\\([^)]*\\)[\\s\\S]*?\\n\\}`);
  const m = html.match(re);
  if (!m) throw new Error('未找到函数 ' + name);
  return m[0];
}

// mock 环境
let pickedRoles = ['freud', 'jung', 'adler'];
const roleData = { min_roles: 2, max_roles: 4 };
let renderCalls = 0;
const roleCountEl = { textContent: '', classList: { _s: new Set(),
  add(c){this._s.add(c)}, remove(c){this._s.delete(c)}, contains(c){return this._s.has(c)} } };
global.document = { getElementById: id => id === 'roleCount' ? roleCountEl : null };
global.renderRoles = () => { renderCalls++; };
global.clearTimeout = () => {};
global.setTimeout = () => 0;

const flashSrc = extract('flashRoleHint');
const toggleSrc = extract('toggleRole');
eval(flashSrc + '\n' + toggleSrc + '\nvar roleHintTimer = null;');
// 上面 var 提升，确保 roleHintTimer 可见

function check(name, cond) {
  console.log((cond ? 'PASS ' : 'FAIL ') + name);
  if (!cond) process.exitCode = 1;
}

// 1) 3 人时取消一位 -> 成功变 2 人
toggleRole('adler');
check('3人取消1位成功', pickedRoles.length === 2 && !pickedRoles.includes('adler'));

// 2) 2 人时再取消 -> 现在允许取消到 1 位（换人时可先清空）
toggleRole('jung');
check('2人时仍能取消(降到1位)', pickedRoles.length === 1 && !pickedRoles.includes('jung'));

// 3) 继续取消到 0 位，也不被拦截
toggleRole('freud');
check('可取消到0位', pickedRoles.length === 0);

// 4) 从 0 位重新加，能加满到 4 位
toggleRole('zhuangzi'); toggleRole('zen'); toggleRole('adler'); toggleRole('klein');
check('从0加满到4位', pickedRoles.length === 4);
roleCountEl.textContent = ''; roleCountEl.classList._s.clear();
toggleRole('milgram');
check('4人时新增被拦截(仍4位)', pickedRoles.length === 4 && !pickedRoles.includes('milgram'));
check('给出上限提示', /最多同时 4 位/.test(roleCountEl.textContent));

if (!process.exitCode) console.log('\n全部通过：取消勾选边界与提示正常');
