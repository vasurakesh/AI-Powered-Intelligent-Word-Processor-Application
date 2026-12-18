/**
 * Spoken commands for dictation: turns a recognised utterance ("hello comma how are you question mark")
 * into text and editing steps ("Hello, how are you?").
 *
 * Works with both speech engines: Vosk returns lower-case words without punctuation, Whisper returns
 * sentences with punctuation and capitals. Spacing and capitals are decided from the text before the
 * cursor, so punctuation attaches to the previous word even across pauses.
 */

/** How a symbol joins its neighbours. */
type Attach =
  | "left"   // joins the previous word: , . ! ? : ; ) ” %
  | "right"  // joins the next word: ( “ #
  | "both"   // no space either side: - / ' @ _
  | "none";  // spaced like a word: | – & *

export type Piece =
  | { kind: "word"; text: string }
  | { kind: "symbol"; text: string; attach: Attach; endsSentence?: boolean }
  | { kind: "newSentence" }
  | { kind: "paragraph" }
  | { kind: "newline" }
  | { kind: "deleteWord" }
  | { kind: "scratch" }
  | { kind: "stop" };

interface Command {
  pattern: string;
  piece: Piece;
}

const ADD = "(?:(?:add|insert|put|type|give|place)(?: an?| the)? )";
const SUFFIX = "(?: here| symbol| sign| character| mark)?";

/** Punctuation and symbols; `prefixed` ones also need "add"/"insert" ("add period") because the bare word is common. */
const SYMBOLS: { words: string; text: string; attach: Attach; endsSentence?: boolean; prefixed?: boolean }[] = [
  { words: "comma", text: ",", attach: "left" },
  { words: "full ?stop|fullstop", text: ".", attach: "left", endsSentence: true },
  { words: "period|dot|point", text: ".", attach: "left", endsSentence: true, prefixed: true },
  { words: "exclamation(?: mark| point| sign)?|exclamatory mark", text: "!", attach: "left", endsSentence: true },
  { words: "question mark|question sign|interrogation mark", text: "?", attach: "left", endsSentence: true },
  { words: "semi ?colon", text: ";", attach: "left" },
  { words: "colon", text: ":", attach: "left" },
  { words: "pipe(?: symbol| sign| character| bar)?|vertical (?:bar|line)", text: "|", attach: "none" },
  { words: "ellipsis|dot dot dot", text: "…", attach: "left" },
  { words: "hyphen", text: "-", attach: "both" },
  { words: "dash", text: "–", attach: "none" },
  { words: "(?:open|left|opening) (?:bracket|brackets|parenthesis|parentheses|round bracket)|bracket open", text: "(", attach: "right" },
  { words: "(?:close|right|closing) (?:bracket|brackets|parenthesis|parentheses|round bracket)|bracket close", text: ")", attach: "left" },
  { words: "(?:open|left|opening) square bracket", text: "[", attach: "right" },
  { words: "(?:close|right|closing) square bracket", text: "]", attach: "left" },
  { words: "(?:open|begin|start|opening) (?:quote|quotes|quotation|quotation marks?|inverted commas?)", text: "“", attach: "right" },
  { words: "(?:close|end|closing) (?:quote|quotes|quotation|quotation marks?|inverted commas?)|unquote", text: "”", attach: "left" },
  { words: "apostrophe", text: "’", attach: "both" },
  { words: "(?:forward )?slash", text: "/", attach: "both" },
  { words: "backslash|back slash", text: "\\", attach: "both" },
  { words: "ampersand|and sign", text: "&", attach: "none" },
  { words: "at sign|at symbol|at the rate(?: of)?(?= sign| symbol|$)", text: "@", attach: "both" },
  { words: "underscore", text: "_", attach: "both" },
  { words: "percent sign|per cent sign|percentage sign", text: "%", attach: "left" },
  { words: "hash ?tag|hash sign|hash symbol|pound sign", text: "#", attach: "right" },
  { words: "asterisk|star symbol", text: "*", attach: "none" },
  { words: "plus sign", text: "+", attach: "none" },
  { words: "equals? sign", text: "=", attach: "none" },
  { words: "dollar sign", text: "$", attach: "right" },
  { words: "rupees? sign|rupees? symbol", text: "₹", attach: "right" },
];

const SENTENCE = "(?:sentence|sentences|line)";
const COMMANDS: Command[] = [
  // "end this sentence here and start a new sentence", "end the sentence", "start new sentence", "next sentence"
  { pattern: `(?:end|finish|close) (?:this |the |that )?${SENTENCE}(?: here| now)?(?:,? and)?(?: (?:start|begin|make)(?: a| the)? (?:new|next|another) sentence)?`, piece: { kind: "newSentence" } },
  { pattern: "(?:start|begin|make)(?: a| the)? (?:new|next|another) sentence|new sentence|next sentence", piece: { kind: "newSentence" } },
  { pattern: "(?:new|next|start a new|start new) paragraph|press enter|enter key", piece: { kind: "paragraph" } },
  { pattern: "(?:new|next) line|line break", piece: { kind: "newline" } },
  { pattern: "(?:delete|remove|erase) (?:the )?(?:last|previous) word|backspace word", piece: { kind: "deleteWord" } },
  { pattern: "scratch that|delete that|undo that|remove that", piece: { kind: "scratch" } },
  { pattern: "stop (?:dictation|dictating|listening|recording)", piece: { kind: "stop" } },
  ...SYMBOLS.map((s) => ({
    pattern: s.prefixed ? `${ADD}(?:${s.words})${SUFFIX}` : `${ADD}?(?:${s.words})${SUFFIX}`,
    piece: { kind: "symbol", text: s.text, attach: s.attach, endsSentence: s.endsSentence } as Piece,
  })),
];

const COMPILED = COMMANDS.map((c) => ({ re: new RegExp(`^(?:${c.pattern})(?= |$)`), piece: c.piece }));

/** Lower-case word without the punctuation Whisper attaches ("Comma." -> "comma"). */
function normalize(token: string): string {
  return token.toLowerCase().replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}']+$/gu, "").replace(/’/g, "'");
}

/** Split an utterance into words, symbols and commands. */
export function parseUtterance(utterance: string): Piece[] {
  const tokens = utterance.trim().split(/\s+/).filter(Boolean);
  const norm = tokens.map(normalize);
  const pieces: Piece[] = [];
  let i = 0;
  while (i < tokens.length) {
    if (!norm[i]) {  // a bare punctuation token from Whisper, e.g. "-" or "…"
      pieces.push(symbolFromText(tokens[i]));
      i += 1;
      continue;
    }
    // "literal comma" / "literally full stop" types the words instead of the symbol
    if ((norm[i] === "literal" || norm[i] === "literally") && i + 1 < tokens.length && matchAt(norm, i + 1)) {
      const consumed = matchAt(norm, i + 1)!.consumed;
      for (let k = i + 1; k <= i + consumed; k += 1) pieces.push({ kind: "word", text: tokens[k] });
      i += consumed + 1;
      continue;
    }
    const m = matchAt(norm, i);
    if (m) {
      pieces.push(m.piece);
      i += m.consumed;
      continue;
    }
    pieces.push({ kind: "word", text: tokens[i] });
    i += 1;
  }
  return pieces;
}

function matchAt(norm: string[], i: number): { piece: Piece; consumed: number } | null {
  const rest = norm.slice(i).join(" ");
  let best: { piece: Piece; consumed: number } | null = null;
  for (const c of COMPILED) {
    const m = c.re.exec(rest);
    if (!m || !m[0].trim()) continue;
    const consumed = m[0].trim().split(/\s+/).length;
    if (!best || consumed > best.consumed) best = { piece: c.piece, consumed };
  }
  return best;
}

function symbolFromText(text: string): Piece {
  if (/^[,.!?;:…)\]”%]+$/.test(text)) return { kind: "symbol", text, attach: "left", endsSentence: /[.!?]$/.test(text) };
  if (/^[(\[“#$₹]+$/.test(text)) return { kind: "symbol", text, attach: "right" };
  if (/^[-/'’@_\\]+$/.test(text)) return { kind: "symbol", text, attach: "both" };
  return { kind: "word", text };
}

// ----------------------------------------------------------------------------- formatting

const NO_SPACE_AFTER = /[\s(\[“‘"/\\\-'’@_#$₹]$/;
const SENTENCE_END = /[.!?]["”’')\]]*\s*$/;

export interface Insertion {
  /** Characters (spaces) to delete before the cursor first. */
  deleteBefore: number;
  text: string;
}

function capitalize(word: string): string {
  const i = word.search(/\p{L}/u);
  return i < 0 ? word : word.slice(0, i) + word[i].toUpperCase() + word.slice(i + 1);
}

export interface FormatOptions {
  /**
   * The engine capitalises every utterance (Whisper). The first word of an utterance that continues a
   * sentence is then lower-cased ("I am" + "Fine." -> "I am fine."), unless it looks like a name or acronym
   * that stays capitalised elsewhere in the utterance.
   */
  engineCapitalises?: boolean;
}

/**
 * Format a run of words and symbols for insertion after `before` (the text before the cursor in the
 * current paragraph).
 */
export function formatRun(pieces: Piece[], before: string, options: FormatOptions = {}): Insertion {
  let deleteBefore = 0;
  let out = "";
  let forceCap = false;
  let joinNext = false; // previous symbol attaches to the next word
  const context = () => before.slice(0, before.length - deleteBefore) + out;
  const trimRight = () => {
    const trimmed = out.replace(/\s+$/, "");
    if (trimmed !== out) { out = trimmed; return; }
    if (!out) {
      const m = /[ \t\u00a0]+$/.exec(before.slice(0, before.length - deleteBefore));
      if (m) deleteBefore += m[0].length;
    }
  };
  const needsSpace = () => {
    const ctx = context();
    return ctx.length > 0 && !joinNext && !NO_SPACE_AFTER.test(ctx);
  };
  const atSentenceStart = () => {
    const ctx = context();
    return forceCap || !ctx.trim() || SENTENCE_END.test(ctx);
  };

  let first = true;
  for (const piece of pieces) {
    if (piece.kind === "word") {
      let word = piece.text;
      if (first && options.engineCapitalises && !atSentenceStart() && /^\p{Lu}\p{Ll}+[^\p{L}]*$/u.test(word)
          && !/^I(?:'|’|$)/.test(word)) {
        word = word[0].toLowerCase() + word.slice(1);
      }
      first = false;
      if (/^i('|’|$)/i.test(word) && /^i(('|’)(m|ll|ve|d|s))?$/i.test(word.replace(/[^\p{L}'’]/gu, ""))) word = "I" + word.slice(1);
      if (atSentenceStart()) word = capitalize(word);
      if (needsSpace()) out += " ";
      out += word;
      forceCap = false;
      joinNext = false;
    } else if (piece.kind === "symbol") {
      if (piece.attach === "left" || piece.attach === "both") {
        trimRight();
        // Whisper already ended the sentence ("stop." + "full stop"): don't double it
        if (piece.endsSentence && /[.!?]$/.test(context())) { joinNext = false; continue; }
        if (piece.text === "," && /,$/.test(context())) continue;
        out += piece.text;
        joinNext = piece.attach === "both";
      } else {
        if (needsSpace()) out += " ";
        out += piece.text;
        joinNext = piece.attach === "right";
      }
      if (piece.endsSentence) forceCap = true;
      else if (piece.attach !== "right") forceCap = false;
    } else if (piece.kind === "newSentence") {
      trimRight();
      const ctx = context();
      if (ctx.trim() && !/[.!?]["”’')\]]*$/.test(ctx)) out += ".";
      forceCap = true;
      joinNext = false;
    }
  }
  return { deleteBefore, text: out };
}

/** Plain-text model of applying an utterance; the editor does the same with real positions (tests, previews). */
export function applyToText(before: string, utterance: string, options: FormatOptions = {}): string {
  let text = before;
  let run: Piece[] = [];
  const flush = () => {
    if (!run.length) return;
    const para = text.slice(text.lastIndexOf("\n") + 1);
    const ins = formatRun(run, para, options);
    text = text.slice(0, text.length - ins.deleteBefore) + ins.text;
    run = [];
  };
  for (const piece of parseUtterance(utterance)) {
    if (piece.kind === "word" || piece.kind === "symbol" || piece.kind === "newSentence") { run.push(piece); continue; }
    flush();
    if (piece.kind === "paragraph" || piece.kind === "newline") text = text.replace(/[ \t]+$/, "") + "\n";
    else if (piece.kind === "deleteWord") text = text.replace(/\s*\S+\s*$/, "");
  }
  flush();
  return text;
}

/** Shown in the dictation help. */
export const COMMAND_HELP: { say: string; does: string }[] = [
  { say: "comma · full stop · question mark · exclamation mark", does: ", . ? !" },
  { say: "colon · semicolon · pipe symbol · hyphen · dash", does: ": ; | - –" },
  { say: "open bracket … close bracket · open quote … close quote", does: "( ) “ ”" },
  { say: "end this sentence and start a new sentence · new sentence", does: "Ends the sentence; next word gets a capital" },
  { say: "new line · new paragraph", does: "Line break / new paragraph" },
  { say: "delete last word · scratch that", does: "Removes the last word / the last thing you said" },
  { say: "literal comma", does: "Types the word “comma”" },
  { say: "stop dictation", does: "Turns the microphone off" },
];
