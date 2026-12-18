import { Extension } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey, type EditorState, type Transaction } from "@tiptap/pm/state";
import { Decoration, DecorationSet, type EditorView } from "@tiptap/pm/view";
import type { AIIssue } from "../../api/types";

/**
 * Real-time grammar / spelling / style underlines.
 *
 * Text of each textblock is extracted with `blockText` (one character per
 * inline position, so offsets map 1:1 to document positions). Results from the
 * server are applied per block only if the block text is unchanged; edits
 * inside a block immediately drop that block's underlines.
 */

export const aiUnderlineKey = new PluginKey<UnderlineState>("aiUnderline");

export interface UnderlineState {
  decorations: DecorationSet;
}

export interface IssueClick {
  issue: AIIssue;
  from: number;
  to: number;
  rect: DOMRect;
}

export const OBJECT_CHAR = "￼";

/** Text of a textblock where every inline leaf counts as exactly one character. */
export function blockText(node: PMNode): string {
  let text = "";
  node.forEach((child) => {
    if (child.isText) text += child.text;
    else if (child.type.name === "hardBreak") text += "\n";
    else text += OBJECT_CHAR;
  });
  return text;
}

/** Text with deleted tracked changes removed would shift offsets, so analysis uses the raw text. */
export interface TextBlock {
  pos: number;
  node: PMNode;
  text: string;
  kind: string;
}

export function textBlocks(doc: PMNode): TextBlock[] {
  const blocks: TextBlock[] = [];
  doc.descendants((node, pos, parent) => {
    if (node.isTextblock) {
      let kind = node.type.name === "heading" ? "heading" : "paragraph";
      if (parent?.type.name === "listItem") kind = "listItem";
      else if (parent?.type.name === "tableCell" || parent?.type.name === "tableHeader") kind = "tableCell";
      blocks.push({ pos, node, text: blockText(node), kind });
      return false;
    }
    return true;
  });
  return blocks;
}

function changedRanges(tr: Transaction): [number, number][] {
  const ranges: [number, number][] = [];
  tr.mapping.maps.forEach((map, i) => {
    map.forEach((_oldStart, _oldEnd, newStart, newEnd) => {
      let from = newStart;
      let to = newEnd;
      for (let j = i + 1; j < tr.mapping.maps.length; j++) {
        from = tr.mapping.maps[j].map(from, -1);
        to = tr.mapping.maps[j].map(to, 1);
      }
      ranges.push([from, to]);
    });
  });
  return ranges;
}

export const AIUnderline = Extension.create<{ onIssueClick: (click: IssueClick) => void }>({
  name: "aiUnderline",

  addOptions() {
    return { onIssueClick: () => undefined };
  },

  addProseMirrorPlugins() {
    const options = this.options;
    return [
      new Plugin<UnderlineState>({
        key: aiUnderlineKey,
        state: {
          init: () => ({ decorations: DecorationSet.empty }),
          apply(tr, value, _old, newState) {
            let decorations = value.decorations;
            if (tr.docChanged) {
              decorations = decorations.map(tr.mapping, tr.doc);
              // Drop only the underlines the edit touches (other underlines in the block stay visible
              // until the debounced re-analysis replaces the block's issues).
              const size = newState.doc.content.size;
              for (const [from, to] of changedRanges(tr)) {
                const touched = decorations.find(Math.max(0, from - 1), Math.min(size, to + 1))
                  .filter((d) => d.from <= to && d.to >= from);
                decorations = decorations.remove(touched);
              }
            }
            const meta = tr.getMeta(aiUnderlineKey) as
              | { type: "set"; blocks: { pos: number; text: string; issues: AIIssue[] }[] }
              | { type: "clear" }
              | { type: "remove"; id: string }
              | undefined;
            if (meta?.type === "clear") return { decorations: DecorationSet.empty };
            if (meta?.type === "remove") {
              return { decorations: decorations.remove(decorations.find(undefined, undefined, (spec) => spec.issue?.id === meta.id)) };
            }
            if (meta?.type === "set") {
              for (const block of meta.blocks) {
                const node = newState.doc.nodeAt(block.pos);
                if (!node || !node.isTextblock || blockText(node) !== block.text) continue; // stale
                const start = block.pos + 1;
                const end = block.pos + node.nodeSize - 1;
                decorations = decorations.remove(decorations.find(start, end));
                const added = block.issues
                  .filter((i) => i.end > i.start && i.end <= block.text.length)
                  .map((issue) => Decoration.inline(start + issue.start, start + issue.end, {
                    // Sentence rewrites ("Improve your text") live in the side panel; they are not underlined.
                    class: issue.rule === "LLM_REWRITE" ? "wp-rewrite" : `wp-issue wp-issue-${issue.type}`,
                    "data-issue-id": issue.id,
                  }, { issue, inclusiveStart: false, inclusiveEnd: false }));
                decorations = decorations.add(newState.doc, added);
              }
            }
            return { decorations };
          },
        },
        props: {
          decorations(state: EditorState) {
            return aiUnderlineKey.getState(state)?.decorations;
          },
          handleClick(view: EditorView, pos: number, event: MouseEvent) {
            const target = event.target as HTMLElement | null;
            const el = target?.closest?.(".wp-issue") as HTMLElement | null;
            if (!el) return false;
            const set = aiUnderlineKey.getState(view.state)?.decorations;
            const found = set?.find(pos, pos).filter((d) => d.spec.issue) ?? [];
            const deco = found.find((d) => d.spec.issue.id === el.dataset.issueId) ?? found[0];
            if (!deco) return false;
            options.onIssueClick({ issue: deco.spec.issue as AIIssue, from: deco.from, to: deco.to, rect: el.getBoundingClientRect() });
            return false;
          },
        },
      }),
    ];
  },
});

export function setBlockIssues(view: EditorView, blocks: { pos: number; text: string; issues: AIIssue[] }[]) {
  view.dispatch(view.state.tr.setMeta(aiUnderlineKey, { type: "set", blocks }).setMeta("addToHistory", false));
}

export function clearIssues(view: EditorView) {
  view.dispatch(view.state.tr.setMeta(aiUnderlineKey, { type: "clear" }).setMeta("addToHistory", false));
}

export function removeIssue(view: EditorView, id: string) {
  view.dispatch(view.state.tr.setMeta(aiUnderlineKey, { type: "remove", id }).setMeta("addToHistory", false));
}

export function allIssues(state: EditorState): { issue: AIIssue; from: number; to: number }[] {
  const set = aiUnderlineKey.getState(state)?.decorations;
  if (!set) return [];
  return set.find().filter((d) => d.spec.issue).map((d) => ({ issue: d.spec.issue as AIIssue, from: d.from, to: d.to }));
}
