import {EditorView, basicSetup} from "codemirror";
import {EditorState} from "@codemirror/state";
import {python} from "@codemirror/lang-python";
import {oneDark} from "@codemirror/theme-one-dark";
window.QuirketCM = {
  create(parent, doc, readOnly, onChange) {
    return new EditorView({parent, state: EditorState.create({doc, extensions: [
      basicSetup, python(), oneDark, EditorState.readOnly.of(!!readOnly), EditorView.editable.of(!readOnly),
      EditorView.updateListener.of(u => { if (u.docChanged && onChange) onChange(u.state.doc.toString()); }),
      EditorView.theme({"&": {height: "100%", fontSize: "12px"}, ".cm-scroller": {overflow: "auto"}})]})});
  },
  get(view) { return view.state.doc.toString(); },
  gotoLine(view, n) { const l = view.state.doc.line(Math.max(1, Math.min(n, view.state.doc.lines)));
    view.dispatch({selection: {anchor: l.from}, scrollIntoView: true}); view.focus(); }
};
