// zasbiz-calc — floating calculator with sci-fi styling.
// Demonstrates: statusbar.add with command, self-injected UI + styles, real interactive logic.
export default function activate(zasbiz) {
  const style = document.createElement('style');
  style.textContent = `
    #zcalc-panel {
      position: fixed; right: 24px; bottom: 64px;
      width: 240px; padding: 14px;
      background: rgba(2, 12, 24, 0.95);
      backdrop-filter: blur(20px) saturate(1.4);
      border: 1px solid rgba(0,212,255,0.35);
      border-radius: 10px;
      box-shadow: 0 8px 32px rgba(0,212,255,0.25), inset 0 0 24px rgba(0,212,255,0.05);
      z-index: 5000;
      display: none;
      font-family: 'Orbitron', 'Consolas', monospace;
      user-select: none;
    }
    #zcalc-panel::before, #zcalc-panel::after {
      content: ''; position: absolute; width: 12px; height: 12px;
      border: 2px solid #00d4ff; opacity: 0.65;
    }
    #zcalc-panel::before { top: 4px; left: 4px; border-right: none; border-bottom: none; }
    #zcalc-panel::after  { bottom: 4px; right: 4px; border-left: none; border-top: none; }
    #zcalc-panel.show { display: block; animation: zcalcIn 0.18s ease-out; }
    @keyframes zcalcIn { from { transform: translateY(10px); opacity: 0; } to { transform: none; opacity: 1; } }
    .zcalc-head {
      display: flex; justify-content: space-between; align-items: center;
      font-size: 9px; letter-spacing: 3px; color: #00d4ff; margin-bottom: 8px;
      text-shadow: 0 0 8px #00d4ff60;
    }
    .zcalc-close {
      cursor: pointer; color: #7fa8c4; font-size: 14px;
      width: 20px; height: 20px; border-radius: 50%;
      display: flex; align-items: center; justify-content: center;
    }
    .zcalc-close:hover { background: rgba(255,56,96,0.25); color: #ff3860; }
    .zcalc-display {
      font-family: 'Share Tech Mono', monospace;
      font-size: 22px; color: #ffd166;
      background: rgba(0,0,0,0.4); border: 1px solid rgba(255,209,102,0.2);
      border-radius: 6px; padding: 10px 12px; text-align: right;
      margin-bottom: 4px; min-height: 26px; word-break: break-all;
      text-shadow: 0 0 8px #ffd16660;
    }
    .zcalc-sub {
      font-family: 'Share Tech Mono', monospace;
      font-size: 11px; color: #7fa8c4;
      padding: 0 12px 8px; text-align: right; min-height: 14px;
    }
    .zcalc-grid {
      display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;
    }
    .zcalc-btn {
      font-family: 'Orbitron', monospace; font-weight: 700; font-size: 13px;
      padding: 10px 0; cursor: pointer;
      background: rgba(0,212,255,0.06);
      border: 1px solid rgba(0,212,255,0.22);
      border-radius: 5px; color: #d0e7f5;
      transition: all 0.12s ease;
    }
    .zcalc-btn:hover { background: rgba(0,212,255,0.18); border-color: #00d4ff; box-shadow: 0 0 10px rgba(0,212,255,0.4); }
    .zcalc-btn:active { transform: scale(0.95); }
    .zcalc-btn.op { color: #ffd166; border-color: rgba(255,209,102,0.35); }
    .zcalc-btn.op:hover { background: rgba(255,209,102,0.18); box-shadow: 0 0 10px rgba(255,209,102,0.4); }
    .zcalc-btn.eq { color: #001520; background: #00d4ff; font-weight: 900; }
    .zcalc-btn.eq:hover { background: #5ee5ff; box-shadow: 0 0 18px #00d4ff; }
    .zcalc-btn.fn { color: #ff3860; border-color: rgba(255,56,96,0.35); }
    .zcalc-btn.zero { grid-column: span 2; }
  `;
  document.head.appendChild(style);

  const panel = document.createElement('div');
  panel.id = 'zcalc-panel';
  panel.innerHTML = `
    <div class="zcalc-head">
      <span>// CALCULATOR</span>
      <span class="zcalc-close" title="Close">×</span>
    </div>
    <div class="zcalc-display" id="zcalc_display">0</div>
    <div class="zcalc-sub"    id="zcalc_sub"></div>
    <div class="zcalc-grid">
      <button class="zcalc-btn fn" data-k="AC">AC</button>
      <button class="zcalc-btn fn" data-k="DEL">⌫</button>
      <button class="zcalc-btn op" data-k="%">%</button>
      <button class="zcalc-btn op" data-k="/">÷</button>
      <button class="zcalc-btn" data-k="7">7</button>
      <button class="zcalc-btn" data-k="8">8</button>
      <button class="zcalc-btn" data-k="9">9</button>
      <button class="zcalc-btn op" data-k="*">×</button>
      <button class="zcalc-btn" data-k="4">4</button>
      <button class="zcalc-btn" data-k="5">5</button>
      <button class="zcalc-btn" data-k="6">6</button>
      <button class="zcalc-btn op" data-k="-">−</button>
      <button class="zcalc-btn" data-k="1">1</button>
      <button class="zcalc-btn" data-k="2">2</button>
      <button class="zcalc-btn" data-k="3">3</button>
      <button class="zcalc-btn op" data-k="+">+</button>
      <button class="zcalc-btn zero" data-k="0">0</button>
      <button class="zcalc-btn" data-k=".">.</button>
      <button class="zcalc-btn eq" data-k="=">=</button>
    </div>
  `;
  document.body.appendChild(panel);

  let expr = '';
  const disp = panel.querySelector('#zcalc_display');
  const sub  = panel.querySelector('#zcalc_sub');

  function render() {
    disp.textContent = expr || '0';
  }

  function safeEval(s) {
    if (!/^[0-9+\-*/().% ]+$/.test(s)) return null;
    try {
      // tslint:disable-next-line:function-constructor
      const v = Function('"use strict"; return (' + s + ');')();
      if (typeof v !== 'number' || !isFinite(v)) return null;
      return Math.round(v * 1e12) / 1e12;
    } catch (e) { return null; }
  }

  function press(k) {
    if (k === 'AC') { expr = ''; sub.textContent = ''; render(); return; }
    if (k === 'DEL') { expr = expr.slice(0, -1); render(); return; }
    if (k === '=') {
      const v = safeEval(expr);
      if (v === null) { sub.textContent = expr ? 'error' : ''; return; }
      sub.textContent = expr + ' =';
      expr = String(v);
      render();
      return;
    }
    // Avoid leading double-op
    if ('+-*/.%'.includes(k) && (expr === '' || '+-*/.%'.includes(expr.slice(-1)))) {
      if (expr === '' && k !== '-') return;
      if (expr && '+-*/.%'.includes(expr.slice(-1))) {
        expr = expr.slice(0, -1);
      }
    }
    expr += k;
    render();
  }

  panel.querySelectorAll('.zcalc-btn').forEach(btn => {
    btn.addEventListener('click', () => press(btn.dataset.k));
  });
  panel.querySelector('.zcalc-close').addEventListener('click', () => panel.classList.remove('show'));

  // Keyboard input while panel is open
  document.addEventListener('keydown', (e) => {
    if (!panel.classList.contains('show')) return;
    if (document.activeElement && ['INPUT','TEXTAREA'].includes(document.activeElement.tagName)) return;
    const k = e.key;
    if (/^[0-9+\-*/.%]$/.test(k)) { press(k); e.preventDefault(); }
    else if (k === 'Enter' || k === '=') { press('='); e.preventDefault(); }
    else if (k === 'Backspace') { press('DEL'); e.preventDefault(); }
    else if (k === 'Escape') { panel.classList.remove('show'); e.preventDefault(); }
    else if (k === 'c' || k === 'C') { press('AC'); e.preventDefault(); }
  });

  zasbiz.statusbar.add({
    id: 'calc.toggle',
    text: '🧮 CALC',
    tooltip: 'Open calculator (Esc to close)',
    align: 'right',
    command: () => panel.classList.toggle('show'),
  });

  zasbiz.log('calculator ready (click 🧮 CALC in status bar)');
}
