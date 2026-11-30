import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Spoken replies using the browser's built-in speechSynthesis.
 * Playback speed only changes how fast replies are read aloud; it does not
 * affect speech recognition or how quickly BahiCheck processes an entry.
 */

export const PLAYBACK_RATES = [1, 1.25, 1.5, 2] as const;
export type PlaybackRate = (typeof PLAYBACK_RATES)[number];
export const DEFAULT_RATE: PlaybackRate = 1.25;

const LS_ENABLED = "bahicheck.speak";
const LS_RATE = "bahicheck.rate";

export function speechOutputSupported(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
}

function synth(): SpeechSynthesis | null {
  return typeof window !== "undefined" && window.speechSynthesis ? window.speechSynthesis : null;
}

export function loadRate(): PlaybackRate {
  try {
    const v = Number(localStorage.getItem(LS_RATE));
    return (PLAYBACK_RATES as readonly number[]).includes(v) ? (v as PlaybackRate) : DEFAULT_RATE;
  } catch {
    return DEFAULT_RATE;
  }
}

export function rateLabel(r: number): string {
  return `${r}×`;
}

/**
 * Keep spoken replies short: drop bracketed breakdowns and anything after a
 * colon (lists of names). The full answer always stays on screen.
 * "4 customers owe you ₹1,800 in total: Lakshmi ₹700, …" -> "4 customers owe you ₹1,800 in total."
 */
export function toSpokenText(text: string): string {
  let t = text.replace(/\s*\([^)]*\)/g, "");
  const colon = t.indexOf(":");
  if (colon > 0) t = t.slice(0, colon).trimEnd() + ".";
  t = t.replace(/−?₹([\d,]+(?:\.\d+)?)/g, (_m, n: string) => `${n.replace(/,/g, "")} rupees`);
  return t.replace(/\s+/g, " ").replace(/\.\.$/, ".").trim();
}

export interface VoiceReplies {
  supported: boolean;
  enabled: boolean;
  setEnabled: (v: boolean) => void;
  rate: PlaybackRate;
  setRate: (r: PlaybackRate) => void;
  speaking: boolean;
  lastText: string | null;
  error: string | null;
  say: (text: string) => void;
  stop: () => void;
  replay: () => void;
}

export function useVoiceReplies(lang = "en-IN"): VoiceReplies {
  const supported = speechOutputSupported();
  const [enabled, setEnabledState] = useState(() => supported && localStorage.getItem(LS_ENABLED) !== "off");
  const [rate, setRateState] = useState<PlaybackRate>(loadRate);
  const [speaking, setSpeaking] = useState(false);
  const [lastText, setLastText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rateRef = useRef(rate);
  rateRef.current = rate;
  const current = useRef<SpeechSynthesisUtterance | null>(null);

  const stop = useCallback(() => {
    current.current = null;
    setSpeaking(false);
    synth()?.cancel();
  }, [supported]);

  const play = useCallback(
    (spoken: string) => {
      if (!supported || !spoken) return;
      try {
        const ss = synth();
        if (!ss) return;
        ss.cancel(); // never overlap two replies
        const u = new SpeechSynthesisUtterance(spoken);
        u.lang = lang;
        u.rate = rateRef.current; // read at speak time, so a new speed applies immediately
        const voices = ss.getVoices?.() ?? [];
        const v = voices.find((x) => x.lang === lang) ?? voices.find((x) => x.lang.startsWith("en"));
        if (v) u.voice = v;
        u.onstart = () => current.current === u && setSpeaking(true);
        u.onend = () => {
          if (current.current === u) {
            current.current = null;
            setSpeaking(false);
          }
        };
        u.onerror = (e) => {
          if (current.current !== u) return;
          current.current = null;
          setSpeaking(false);
          if (e.error !== "interrupted" && e.error !== "canceled") setError("Voice reply couldn't play. The answer is shown on screen.");
        };
        current.current = u;
        setError(null);
        setSpeaking(false); // shown as speaking only once the browser reports playback started
        ss.speak(u);
      } catch {
        current.current = null;
        setSpeaking(false);
        setError("Voice reply couldn't play. The answer is shown on screen.");
      }
    },
    [supported, lang],
  );

  const say = useCallback(
    (text: string) => {
      const spoken = toSpokenText(text);
      setLastText(spoken);
      if (enabled) play(spoken);
    },
    [enabled, play],
  );

  const replay = useCallback(() => {
    if (lastText) play(lastText);
  }, [lastText, play]);

  const setEnabled = useCallback(
    (v: boolean) => {
      setEnabledState(v);
      try {
        localStorage.setItem(LS_ENABLED, v ? "on" : "off");
      } catch {
        /* storage unavailable */
      }
      if (!v) stop();
    },
    [stop],
  );

  const setRate = useCallback((r: PlaybackRate) => {
    setRateState(r);
    rateRef.current = r;
    try {
      localStorage.setItem(LS_RATE, String(r));
    } catch {
      /* storage unavailable */
    }
  }, []);

  useEffect(() => () => {
    synth()?.cancel();
  }, [supported]);

  return { supported, enabled, setEnabled, rate, setRate, speaking, lastText, error, say, stop, replay };
}
