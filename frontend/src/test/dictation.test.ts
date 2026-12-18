import { describe, expect, it } from "vitest";
import { applyToText, formatRun, parseUtterance } from "../speech/commands";

const say = (utterance: string, before = "") => applyToText(before, utterance);

describe("dictation commands", () => {
  it("capitalises the first word and joins punctuation to the previous word", () => {
    expect(say("hello comma how are you question mark")).toBe("Hello, how are you?");
    expect(say("this is great exclamation mark")).toBe("This is great!");
    expect(say("we are done full stop")).toBe("We are done.");
    expect(say("note colon read this semicolon then that")).toBe("Note: read this; then that");
  });

  it("accepts add / insert in front of commands", () => {
    expect(say("hello add comma world add full stop")).toBe("Hello, world.");
    expect(say("wait insert an exclamation mark")).toBe("Wait!");
    expect(say("the trial period ends add period")).toBe("The trial period ends.");
  });

  it("handles the pipe symbol", () => {
    expect(say("name pipe symbol age pipe city")).toBe("Name | age | city");
  });

  it("ends a sentence and starts a new one with a capital", () => {
    expect(say("it was late end this sentence here and start new sentence we went home")).toBe("It was late. We went home");
    expect(say("first part end the sentence second part")).toBe("First part. Second part");
    expect(say("one new sentence two")).toBe("One. Two");
    // no doubled full stop
    expect(say("done full stop end this sentence and start a new sentence next")).toBe("Done. Next");
  });

  it("continues the text before the cursor across pauses", () => {
    expect(say("comma and more", "Hello")).toBe("Hello, and more");
    expect(say("full stop", "Hello ")).toBe("Hello.");
    expect(say("then we left", "We arrived.")).toBe("We arrived. Then we left");
    expect(say("world", "Hello")).toBe("Hello world");
  });

  it("makes new lines and paragraphs", () => {
    expect(say("first line new line second new paragraph third")).toBe("First line\nSecond\nThird");
  });

  it("brackets and quotes hug their contents", () => {
    expect(say("see open bracket page two close bracket")).toBe("See (page two)");
    expect(say("he said open quote yes close quote")).toBe("He said “yes”");
    expect(say("well known", "")).toBe("Well known");
    expect(say("well hyphen known")).toBe("Well-known");
  });

  it("capitalises I", () => {
    expect(say("yes i think i'm right", "So")).toBe("So yes I think I'm right");
  });

  it("types command words literally when asked", () => {
    expect(say("the word literal comma is fun")).toBe("The word comma is fun");
  });

  it("deletes the last word", () => {
    expect(say("hello there delete last word friend")).toBe("Hello friend");
  });

  it("works with Whisper output that already has punctuation", () => {
    expect(say("Hello, how are you?")).toBe("Hello, how are you?");
    expect(applyToText("I am", "Fine full stop.", { engineCapitalises: true })).toBe("I am fine.");
    expect(applyToText("Done.", "Next one.", { engineCapitalises: true })).toBe("Done. Next one.");
    expect(say("Thanks.", "Good.")).toBe("Good. Thanks.");
  });

  it("recognises commands and stop", () => {
    expect(parseUtterance("scratch that").map((p) => p.kind)).toEqual(["scratch"]);
    expect(parseUtterance("stop dictation").map((p) => p.kind)).toEqual(["stop"]);
    expect(parseUtterance("comma").map((p) => p.kind)).toEqual(["symbol"]);
  });

  it("deletes spaces before punctuation", () => {
    expect(formatRun(parseUtterance("comma"), "Hello  ")).toEqual({ deleteBefore: 2, text: "," });
  });
});
