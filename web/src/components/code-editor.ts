// CodeMirror 6 editor for Python (algorithms) and YAML (buildings, scenarios, score profiles).
import { indentUnit } from "@codemirror/language";
import { python } from "@codemirror/lang-python";
import { yaml } from "@codemirror/lang-yaml";
import { EditorState } from "@codemirror/state";
import { oneDark } from "@codemirror/theme-one-dark";
import { EditorView, keymap } from "@codemirror/view";
import { indentWithTab } from "@codemirror/commands";
import { basicSetup } from "codemirror";

function prefersDark() {
  const t = document.documentElement.dataset.theme;
  if (t === "dark") return true;
  if (t === "light") return false;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}

export interface CodeEditor {
  view: EditorView;
  get(): string;
  set(text: string): void;
}

export function createCodeEditor(parent: HTMLElement, opts: { doc: string; language: "python" | "yaml";
  onChange?: (text: string) => void; label: string }): CodeEditor {
  const theme = EditorView.theme({
    "&": { fontSize: "13px", border: "1px solid var(--border-strong)", borderRadius: "6px" },
    ".cm-scroller": { fontFamily: "var(--mono)", minHeight: "360px", maxHeight: "70vh" },
    "&.cm-focused": { outline: "2px solid var(--accent)", outlineOffset: "1px" },
  });
  const view = new EditorView({
    parent,
    state: EditorState.create({
      doc: opts.doc,
      extensions: [
        basicSetup,
        keymap.of([indentWithTab]),
        indentUnit.of(opts.language === "python" ? "    " : "  "),
        opts.language === "python" ? python() : yaml(),
        theme,
        prefersDark() ? oneDark : [],
        EditorView.contentAttributes.of({ "aria-label": opts.label }),
        EditorView.updateListener.of((u) => { if (u.docChanged) opts.onChange?.(u.state.doc.toString()); }),
      ],
    }),
  });
  return {
    view,
    get: () => view.state.doc.toString(),
    set: (text: string) => view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } }),
  };
}
