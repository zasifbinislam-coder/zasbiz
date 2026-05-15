// zasbiz-stats — line/char counter for the active editor file.
// Demonstrates: statusbar.add/update + editor.onSwitch + editor.onChange.
export default function activate(zasbiz) {
  const ITEM = 'stats.linechar';

  zasbiz.statusbar.add({
    id: ITEM,
    text: 'ln 0 · ch 0',
    tooltip: 'Lines and characters in the active file',
    align: 'right',
  });

  function recompute() {
    const f = zasbiz.editor.getActiveFile();
    if (!f) {
      zasbiz.statusbar.update(ITEM, { text: 'ln — · ch —' });
      return;
    }
    const content = f.content || '';
    const lines = content === '' ? 0 : content.split('\n').length;
    const chars = content.length;
    zasbiz.statusbar.update(ITEM, {
      text: `ln ${lines.toLocaleString()} · ch ${chars.toLocaleString()}`,
      tooltip: `${lines} lines, ${chars} characters in ${f.rel}`,
    });
  }

  zasbiz.editor.onSwitch(recompute);
  zasbiz.editor.onChange(recompute);
  recompute();

  zasbiz.log('stats extension active');
}
