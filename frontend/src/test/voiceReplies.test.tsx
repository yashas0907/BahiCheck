import { act, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_RATE, PLAYBACK_RATES, toSpokenText, useVoiceReplies } from "../lib/voiceReplies";
import VoiceControls from "../components/VoiceControls";

// Minimal controllable stand-in for window.speechSynthesis (jsdom has none).
class FakeUtterance {
  text: string;
  lang = "";
  rate = 1;
  voice: unknown = null;
  onstart: (() => void) | null = null;
  onend: (() => void) | null = null;
  onerror: ((e: { error: string }) => void) | null = null;
  constructor(text: string) {
    this.text = text;
  }
}

function installSynth() {
  const spoken: FakeUtterance[] = [];
  let active: FakeUtterance | null = null;
  const synth = {
    speak: vi.fn((u: FakeUtterance) => {
      spoken.push(u);
      active = u;
      u.onstart?.();
    }),
    cancel: vi.fn(() => {
      const u = active;
      active = null;
      u?.onerror?.({ error: "interrupted" });
    }),
    getVoices: () => [],
  };
  (window as any).speechSynthesis = synth;
  (window as any).SpeechSynthesisUtterance = FakeUtterance;
  return {
    synth,
    spoken,
    finish() {
      const u = active;
      active = null;
      u?.onend?.();
    },
    fail(error: string) {
      const u = active;
      active = null;
      u?.onerror?.({ error });
    },
  };
}

afterEach(() => {
  delete (window as any).speechSynthesis;
  delete (window as any).SpeechSynthesisUtterance;
});

describe("toSpokenText", () => {
  it("keeps spoken replies short and reads rupees naturally", () => {
    expect(toSpokenText("Ramesh owes you ₹700.")).toBe("Ramesh owes you 700 rupees.");
    expect(toSpokenText("4 customers owe you ₹1,800 in total: Lakshmi ₹700, Ramesh ₹700, Suresh ₹250, Anil ₹150.")).toBe(
      "4 customers owe you 1800 rupees in total.",
    );
    expect(toSpokenText("You received ₹200 through UPI today (₹0 sales, ₹200 udhaar repayments).")).toBe(
      "You received 200 rupees through UPI today.",
    );
  });
});

describe("useVoiceReplies", () => {
  let fake: ReturnType<typeof installSynth>;
  beforeEach(() => {
    fake = installSynth();
  });

  it("defaults to 1.25x and offers exactly 1, 1.25, 1.5 and 2", () => {
    const { result } = renderHook(() => useVoiceReplies());
    expect(DEFAULT_RATE).toBe(1.25);
    expect(result.current.rate).toBe(1.25);
    expect([...PLAYBACK_RATES]).toEqual([1, 1.25, 1.5, 2]);
  });

  it("speaks at each selected speed, applied to the very next reply", () => {
    const { result } = renderHook(() => useVoiceReplies());
    for (const r of PLAYBACK_RATES) {
      act(() => result.current.setRate(r));
      act(() => result.current.say("Ramesh owes you ₹700."));
      expect(fake.spoken.at(-1)!.rate).toBe(r);
      expect(fake.spoken.at(-1)!.text).toBe("Ramesh owes you 700 rupees.");
    }
  });

  it("remembers the speed after a refresh (new mount)", () => {
    const first = renderHook(() => useVoiceReplies());
    act(() => first.result.current.setRate(2));
    first.unmount();
    const second = renderHook(() => useVoiceReplies());
    expect(second.result.current.rate).toBe(2);
    expect(localStorage.getItem("bahicheck.rate")).toBe("2");
  });

  it("ignores a corrupted stored speed", () => {
    localStorage.setItem("bahicheck.rate", "9");
    const { result } = renderHook(() => useVoiceReplies());
    expect(result.current.rate).toBe(1.25);
  });

  it("never overlaps: a new reply cancels the one still playing", () => {
    const { result } = renderHook(() => useVoiceReplies());
    act(() => result.current.say("First reply."));
    act(() => result.current.say("Second reply."));
    expect(fake.synth.cancel).toHaveBeenCalled();
    expect(result.current.speaking).toBe(true);
    expect(result.current.lastText).toBe("Second reply.");
    expect(result.current.error).toBeNull(); // an interruption is not an error
  });

  it("onDone runs after a reply finishes, so the mic can listen for the answer", () => {
    const { result } = renderHook(() => useVoiceReplies());
    const done = vi.fn();
    act(() => result.current.say("Was it paid by cash or UPI?", done));
    expect(done).not.toHaveBeenCalled(); // never while BahiCheck is still talking
    act(() => fake.finish());
    expect(done).toHaveBeenCalledTimes(1);
  });

  it("onDone does not run when a reply is interrupted on purpose", () => {
    const { result } = renderHook(() => useVoiceReplies());
    const done = vi.fn();
    act(() => result.current.say("Was it paid by cash or UPI?", done));
    act(() => result.current.stop());
    act(() => result.current.say("Something else."));
    act(() => fake.finish());
    expect(done).not.toHaveBeenCalled();
  });

  it("onDone still runs when replies are off or playback fails", async () => {
    const { result } = renderHook(() => useVoiceReplies());
    const failed = vi.fn();
    act(() => result.current.say("Cash or UPI?", failed));
    act(() => fake.fail("synthesis-failed"));
    expect(failed).toHaveBeenCalledTimes(1);
    act(() => result.current.setEnabled(false));
    const off = vi.fn();
    act(() => result.current.say("Cash or UPI?", off));
    await act(() => new Promise((r) => setTimeout(r, 0)));
    expect(off).toHaveBeenCalledTimes(1);
  });

  it("stop ends playback and replay speaks the last reply again", () => {
    const { result } = renderHook(() => useVoiceReplies());
    act(() => result.current.say("Ramesh owes you ₹700."));
    expect(result.current.speaking).toBe(true);
    act(() => result.current.stop());
    expect(result.current.speaking).toBe(false);
    act(() => result.current.replay());
    expect(fake.spoken).toHaveLength(2);
    expect(fake.spoken[1].text).toBe("Ramesh owes you 700 rupees.");
    act(() => fake.finish());
    expect(result.current.speaking).toBe(false);
  });

  it("does not speak when replies are turned off, but keeps the text for replay", () => {
    const { result } = renderHook(() => useVoiceReplies());
    act(() => result.current.setEnabled(false));
    act(() => result.current.say("Ramesh owes you ₹700."));
    expect(fake.synth.speak).not.toHaveBeenCalled();
    expect(result.current.lastText).toBe("Ramesh owes you 700 rupees.");
  });

  it("reports a synthesis failure without throwing", () => {
    const { result } = renderHook(() => useVoiceReplies());
    act(() => result.current.say("Hello."));
    act(() => fake.fail("synthesis-failed"));
    expect(result.current.speaking).toBe(false);
    expect(result.current.error).toMatch(/couldn't play/i);
  });
});

describe("VoiceControls", () => {
  it("shows the speed selector, switches speed, and toggles stop/replay", async () => {
    const fake = installSynth();
    function Harness() {
      const voice = useVoiceReplies();
      return (
        <>
          <VoiceControls voice={voice} />
          <button onClick={() => voice.say("Ramesh owes you ₹700.")}>ask</button>
        </>
      );
    }
    render(<Harness />);
    expect(screen.getByRole("radio", { name: /1.25× speed/ })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("radio", { name: /1.5× speed/ }));
    expect(screen.getByRole("radio", { name: /1.5× speed/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("button", { name: /replay/i })).toBeDisabled();
    await userEvent.click(screen.getByText("ask"));
    expect(fake.spoken.at(-1)!.rate).toBe(1.5);
    await userEvent.click(screen.getByRole("button", { name: /stop the spoken reply/i }));
    expect(screen.getByRole("button", { name: /replay/i })).toBeEnabled();
  });

  it("explains gracefully when the browser cannot speak", () => {
    function Harness() {
      return <VoiceControls voice={useVoiceReplies()} />;
    }
    render(<Harness />);
    expect(screen.getByText(/spoken replies aren't available/i)).toBeInTheDocument();
    expect(screen.queryByRole("radiogroup")).not.toBeInTheDocument();
  });
});
