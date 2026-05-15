// zasbiz-term — floating xterm.js terminal that runs PowerShell commands
// through Python's term_run endpoint. Streams output line-by-line back into
// the terminal. Up-arrow history. Ctrl+C aborts the running process.
export default async function activate(zasbiz) {
  const XTERM_VER = '5.3.0';
  const FIT_VER = '0.10.0';

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = src; s.onload = resolve; s.onerror = reject;
      document.head.appendChild(s);
    });
  }
  function loadCss(href) {
    const l = document.createElement('link');
    l.rel = 'stylesheet'; l.href = href;
    document.head.appendChild(l);
  }

  loadCss(`https://cdn.jsdelivr.net/npm/xterm@${XTERM_VER}/css/xterm.css`);
  await loadScript(`https://cdn.jsdelivr.net/npm/xterm@${XTERM_VER}/lib/xterm.js`);
  await loadScript(`https://cdn.jsdelivr.net/npm/@xterm/addon-fit@${FIT_VER}/lib/addon-fit.js`);

  const style = document.createElement('style');
  style.textContent = `
    #zterm-panel {
      position: fixed; left: 264px; right: 384px; bottom: 12px;
      height: 280px; min-height: 120px;
      background: rgba(0, 12, 20, 0.97);
      backdrop-filter: blur(18px);
      border: 1px solid rgba(0,212,255,0.4);
      border-radius: 8px;
      box-shadow: 0 10px 40px rgba(0,212,255,0.25), inset 0 0 28px rgba(0,212,255,0.04);
      z-index: 4500;
      display: none;
      flex-direction: column;
      overflow: hidden;
      font-family: 'Share Tech Mono', monospace;
    }
    body:not(.mode-ide) #zterm-panel { display: none !important; }
    #zterm-panel.show { display: flex; animation: ztermIn 0.22s ease-out; }
    @keyframes ztermIn { from { transform: translateY(20px); opacity: 0; } to { transform: none; opacity: 1; } }
    #zterm-panel::before, #zterm-panel::after {
      content: ''; position: absolute; width: 12px; height: 12px;
      border: 2px solid #00d4ff; opacity: 0.6; pointer-events: none;
    }
    #zterm-panel::before { top: 4px; left: 4px; border-right: none; border-bottom: none; }
    #zterm-panel::after  { bottom: 4px; right: 4px; border-left: none; border-top: none; }
    .zterm-head {
      display: flex; align-items: center; justify-content: space-between;
      padding: 6px 12px;
      font-family: 'Orbitron', monospace; font-weight: 700; font-size: 10px;
      letter-spacing: 2px; color: #00d4ff;
      border-bottom: 1px solid rgba(0,212,255,0.18);
      user-select: none; cursor: ns-resize;
    }
    .zterm-head .actions { display: flex; gap: 8px; align-items: center; }
    .zterm-head .actions span {
      cursor: pointer; padding: 2px 6px; color: #7fa8c4; font-size: 11px;
      border-radius: 3px; transition: all 0.15s ease;
    }
    .zterm-head .actions .clear:hover { color: #00d4ff; background: rgba(0,212,255,0.1); }
    .zterm-head .actions .kill:hover  { color: #ff3860; background: rgba(255,56,96,0.12); }
    .zterm-head .actions .close:hover { color: #ff3860; background: rgba(255,56,96,0.12); }
    #zterm-host { flex: 1; padding: 6px 8px; min-height: 0; }
    .zterm-running { color: #ffd166 !important; text-shadow: 0 0 6px #ffd16660; }
  `;
  document.head.appendChild(style);

  const panel = document.createElement('div');
  panel.id = 'zterm-panel';
  panel.innerHTML = `
    <div class="zterm-head" id="zterm_head">
      <span><span id="zterm_label">// TERMINAL · POWERSHELL</span></span>
      <div class="actions">
        <span class="clear" title="Clear terminal">CLR</span>
        <span class="kill"  title="Kill running command (Ctrl+C)">KILL</span>
        <span class="close" title="Close (Ctrl+\`)">×</span>
      </div>
    </div>
    <div id="zterm-host"></div>
  `;
  document.body.appendChild(panel);

  // Vertical resize via head drag
  let dragStart = null;
  panel.querySelector('#zterm_head').addEventListener('mousedown', (e) => {
    if (e.target.tagName === 'SPAN' && e.target.closest('.actions')) return;
    dragStart = { y: e.clientY, h: panel.offsetHeight };
    document.body.style.cursor = 'ns-resize';
    e.preventDefault();
  });
  window.addEventListener('mousemove', (e) => {
    if (!dragStart) return;
    const dy = dragStart.y - e.clientY;
    const newH = Math.min(window.innerHeight - 100, Math.max(120, dragStart.h + dy));
    panel.style.height = newH + 'px';
    fit && fit.fit();
  });
  window.addEventListener('mouseup', () => {
    if (dragStart) { dragStart = null; document.body.style.cursor = ''; }
  });

  const Terminal = window.Terminal;
  const FitAddon = window.FitAddon && window.FitAddon.FitAddon;
  const term = new Terminal({
    fontFamily: '"Share Tech Mono", "Consolas", monospace',
    fontSize: 13,
    cursorBlink: true,
    cursorStyle: 'bar',
    convertEol: true,
    theme: {
      background: '#000a14',
      foreground: '#d0e7f5',
      cursor: '#00d4ff',
      cursorAccent: '#001520',
      selectionBackground: '#00d4ff40',
      black: '#0a1620', red: '#ff3860', green: '#00ff9d', yellow: '#ffd166',
      blue: '#00d4ff', magenta: '#c792ea', cyan: '#5ee5ff', white: '#d0e7f5',
      brightBlack: '#4f7290', brightRed: '#ff6680', brightGreen: '#5fffb9',
      brightYellow: '#ffe39a', brightBlue: '#5ee5ff', brightMagenta: '#d8b1ff',
      brightCyan: '#aaf3ff', brightWhite: '#ffffff',
    },
  });
  const fit = FitAddon ? new FitAddon() : null;
  if (fit) term.loadAddon(fit);
  term.open(panel.querySelector('#zterm-host'));
  if (fit) fit.fit();
  window.addEventListener('resize', () => fit && fit.fit());

  const PROMPT = '\x1b[36mSir@zasbiz\x1b[0m \x1b[2m·\x1b[0m \x1b[33mPS\x1b[0m \x1b[36m›\x1b[0m ';
  let buffer = '';
  let cursorPos = 0;
  let history = [];
  let histIdx = 0;
  let currentExec = null;
  let running = false;

  function writePrompt() { term.write('\r\n' + PROMPT); buffer = ''; cursorPos = 0; }
  function redrawLine() {
    // Erase current input line then redraw
    term.write('\x1b[2K\r' + PROMPT + buffer);
    if (cursorPos < buffer.length) term.write('\x1b[' + (buffer.length - cursorPos) + 'D');
  }

  // Banner
  term.write('\x1b[36m╔══════════════════════════════════════════════╗\x1b[0m\r\n');
  term.write('\x1b[36m║  ZASBIZ TERMINAL · PowerShell                ║\x1b[0m\r\n');
  term.write('\x1b[36m║  Up/Down: history · Ctrl+C: kill · Ctrl+L: clear ║\x1b[0m\r\n');
  term.write('\x1b[36m╚══════════════════════════════════════════════╝\x1b[0m\r\n');
  term.write(PROMPT);

  // Streaming sink that Python evaluates_js into
  window.zasbiz_term = {
    write(execId, data) {
      if (currentExec !== execId) return;
      term.write(data.replace(/\r?\n/g, '\r\n'));
    },
    done(execId, code) {
      if (currentExec !== execId) return;
      currentExec = null;
      running = false;
      const colour = code === 0 ? '\x1b[32m' : '\x1b[31m';
      term.write(`\r\n${colour}[exit ${code}]\x1b[0m`);
      document.getElementById('zterm_label').classList.remove('zterm-running');
      document.getElementById('zterm_label').textContent = '// TERMINAL · POWERSHELL';
      writePrompt();
    },
    // Open the panel + run a command from outside the terminal (used by F5).
    async runExternal(cmd) {
      if (!panel.classList.contains('show')) {
        panel.classList.add('show');
        setTimeout(() => { fit && fit.fit(); }, 50);
      }
      if (running) {
        term.write(`\r\n\x1b[33m[busy — finish or kill current command first]\x1b[0m\r\n`);
        return;
      }
      term.write(`\x1b[36m${cmd}\x1b[0m`);
      await runCommand(cmd);
    },
  };

  async function runCommand(cmd) {
    if (!cmd.trim()) { writePrompt(); return; }
    if (history[history.length - 1] !== cmd) history.push(cmd);
    histIdx = history.length;
    running = true;
    $('zterm_label').classList.add('zterm-running');
    $('zterm_label').textContent = '// TERMINAL · RUNNING';
    term.write('\r\n');
    const r = await window.pywebview.api.term_run(cmd, '');
    if (!r || !r.ok) {
      term.write('\r\n\x1b[31m[error] ' + (r && r.error || 'failed') + '\x1b[0m');
      running = false;
      $('zterm_label').classList.remove('zterm-running');
      $('zterm_label').textContent = '// TERMINAL · POWERSHELL';
      writePrompt();
      return;
    }
    currentExec = r.exec_id;
  }

  // Input handling — simulate a line-edit experience without a real PTY
  term.onData((data) => {
    if (running) {
      // While a command runs, only Ctrl+C is honoured for kill
      if (data === '\x03') {
        if (currentExec) {
          window.pywebview.api.term_kill(currentExec);
          term.write('\r\n\x1b[31m^C\x1b[0m');
        }
      }
      return;
    }
    if (data === '\r') {
      const cmd = buffer;
      buffer = ''; cursorPos = 0;
      runCommand(cmd);
      return;
    }
    if (data === '\x7f') {  // backspace
      if (cursorPos > 0) {
        buffer = buffer.slice(0, cursorPos - 1) + buffer.slice(cursorPos);
        cursorPos--;
        redrawLine();
      }
      return;
    }
    if (data === '\x03') { // Ctrl+C — abort current line
      term.write('^C'); writePrompt(); return;
    }
    if (data === '\x0c') { // Ctrl+L — clear screen
      term.write('\x1b[2J\x1b[H'); term.write(PROMPT + buffer);
      if (cursorPos < buffer.length) term.write('\x1b[' + (buffer.length - cursorPos) + 'D');
      return;
    }
    if (data === '\x1b[A') { // Up — history
      if (history.length === 0) return;
      histIdx = Math.max(0, histIdx - 1);
      buffer = history[histIdx] || ''; cursorPos = buffer.length;
      redrawLine();
      return;
    }
    if (data === '\x1b[B') { // Down — history
      if (history.length === 0) return;
      histIdx = Math.min(history.length, histIdx + 1);
      buffer = history[histIdx] || ''; cursorPos = buffer.length;
      redrawLine();
      return;
    }
    if (data === '\x1b[D') { // Left
      if (cursorPos > 0) { cursorPos--; term.write('\x1b[1D'); }
      return;
    }
    if (data === '\x1b[C') { // Right
      if (cursorPos < buffer.length) { cursorPos++; term.write('\x1b[1C'); }
      return;
    }
    // Printable
    if (data.length === 1 && data >= ' ' && data.charCodeAt(0) < 0x80) {
      buffer = buffer.slice(0, cursorPos) + data + buffer.slice(cursorPos);
      cursorPos++;
      redrawLine();
    } else if (data.length > 1 && /^[\x20-\x7e]+$/.test(data)) {
      // Paste
      buffer = buffer.slice(0, cursorPos) + data + buffer.slice(cursorPos);
      cursorPos += data.length;
      redrawLine();
    }
  });

  // Header buttons
  panel.querySelector('.clear').addEventListener('click', () => {
    term.write('\x1b[2J\x1b[H' + PROMPT);
  });
  panel.querySelector('.kill').addEventListener('click', () => {
    if (currentExec) {
      window.pywebview.api.term_kill(currentExec);
      term.write('\r\n\x1b[31m[killed]\x1b[0m');
    }
  });
  panel.querySelector('.close').addEventListener('click', () => panel.classList.remove('show'));

  function toggle() {
    const showing = panel.classList.toggle('show');
    if (showing) { setTimeout(() => { fit && fit.fit(); term.focus(); }, 50); }
  }

  // Status-bar button
  zasbiz.statusbar.add({
    id: 'term.toggle',
    text: '▶ TERM',
    tooltip: 'Toggle terminal (Ctrl+`)',
    align: 'right',
    command: toggle,
  });

  // Ctrl+` global shortcut (only in IDE mode)
  document.addEventListener('keydown', (e) => {
    if (!document.body.classList.contains('mode-ide')) return;
    if (e.key === '`' && e.ctrlKey) {
      e.preventDefault();
      toggle();
    }
  });

  zasbiz.log('terminal ready (Ctrl+` or ▶ TERM)');
}
