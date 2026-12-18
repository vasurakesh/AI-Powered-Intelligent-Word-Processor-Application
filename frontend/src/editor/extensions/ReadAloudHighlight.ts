import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

export interface ReadAloudRanges {
  sentence: { from: number; to: number } | null;
  word: { from: number; to: number } | null;
}

export const readAloudKey = new PluginKey<DecorationSet>("readAloudHighlight");

/** Highlights the sentence and word being read aloud (set with the `readAloudKey` transaction meta). */
export const ReadAloudHighlight = Extension.create({
  name: "readAloudHighlight",
  addProseMirrorPlugins() {
    return [
      new Plugin<DecorationSet>({
        key: readAloudKey,
        state: {
          init: () => DecorationSet.empty,
          apply(tr, set) {
            const meta = tr.getMeta(readAloudKey) as ReadAloudRanges | undefined;
            if (meta === undefined) return set.map(tr.mapping, tr.doc);
            const size = tr.doc.content.size;
            const decos: Decoration[] = [];
            const ok = (r: { from: number; to: number } | null): r is { from: number; to: number } =>
              Boolean(r && r.from < r.to && r.from >= 0 && r.to <= size);
            if (ok(meta.sentence)) decos.push(Decoration.inline(meta.sentence.from, meta.sentence.to, { class: "wp-read-sentence" }));
            if (ok(meta.word)) decos.push(Decoration.inline(meta.word.from, meta.word.to, { class: "wp-read-word" }));
            return DecorationSet.create(tr.doc, decos);
          },
        },
        props: { decorations: (state) => readAloudKey.getState(state) },
      }),
    ];
  },
});
