import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Thin, honest wrapper around the browser Web Speech API.
 *
 * - Never fabricates a transcript: text only comes from recognition results.
 * - Exposes explicit states so the UI can show idle / listening / error.
 * - Reports "unsupported" when the browser has no SpeechRecognition.
 */

export type SpeechStatus = "idle" | "listening" | "error" | "unsupported";

export type SpeechErrorKind =
  | "permission-denied"
  | "no-speech"
  | "no-microphone"
  | "network"
  | "language-not-supported"
  | "aborted"
  | "unknown";

export const SPEECH_ERROR_MESSAGES: Record<SpeechErrorKind, string> = {
  "permission-denied":
    "Microphone access is blocked. Allow the microphone for this site in your browser settings, or type the entry below.",
  "no-speech": "I didn't hear anything. Tap the mic and speak a little louder.",
  "no-microphone": "No microphone was found. Connect one, or type the entry below.",
  network: "Speech recognition needs an internet connection in this browser. You can type the entry below.",
  "language-not-supported": "This browser can't recognise the selected language. Try English (India).",
  aborted: "Listening was stopped.",
  unknown: "Something went wrong while listening. Please try again or type below.",
};

export interface RecognitionLanguage {
  code: string;
  label: string;
  hint: string;
  beta?: boolean;
}

export const LANGUAGES: RecognitionLanguage[] = [
  { code: "en-IN", label: "English (India)", hint: "Also understands Hinglish & Kannada words like udhaar, baaki, haaku" },
  { code: "kn-IN", label: "ಕನ್ನಡ Kannada", hint: "Beta — basic Kannada keywords only", beta: true },
];

// Minimal typings — the Web Speech API is not in TypeScript's DOM lib everywhere.
interface RecognitionResultLike {
  isFinal: boolean;
  0: { transcript: string };
}
interface RecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<RecognitionResultLike>;
}
export interface RecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  start(): void;
  stop(): void;
  abort(): void;
  onstart: (() => void) | null;
  onresult: ((e: RecognitionEventLike) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
}
type RecognitionCtor = new () => RecognitionLike;

export function getRecognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function mapSpeechError(code: string): SpeechErrorKind {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return "permission-denied";
    case "no-speech":
      return "no-speech";
    case "audio-capture":
      return "no-microphone";
    case "network":
      return "network";
    case "language-not-supported":
      return "language-not-supported";
    case "aborted":
      return "aborted";
    default:
      return "unknown";
  }
}

export interface UseSpeech {
  supported: boolean;
  status: SpeechStatus;
  interim: string;
  error: SpeechErrorKind | null;
  start: (lang: string) => void;
  stop: () => void;
  cancel: () => void;
}

/** onFinal is called once with the final transcript when the user stops speaking. */
export function useSpeechRecognition(onFinal: (text: string) => void): UseSpeech {
  const Ctor = getRecognitionCtor();
  const supported = Ctor !== null;
  const [status, setStatus] = useState<SpeechStatus>(supported ? "idle" : "unsupported");
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<SpeechErrorKind | null>(null);
  const recRef = useRef<RecognitionLike | null>(null);
  const finalRef = useRef("");
  const cancelledRef = useRef(false);
  const errorRef = useRef<SpeechErrorKind | null>(null);
  const onFinalRef = useRef(onFinal);
  onFinalRef.current = onFinal;

  useEffect(() => () => recRef.current?.abort(), []);

  const start = useCallback(
    (lang: string) => {
      if (!Ctor) {
        setStatus("unsupported");
        return;
      }
      recRef.current?.abort();
      const rec = new Ctor();
      rec.lang = lang;
      rec.continuous = false;
      rec.interimResults = true;
      rec.maxAlternatives = 1;
      finalRef.current = "";
      cancelledRef.current = false;
      errorRef.current = null;
      setInterim("");
      setError(null);

      rec.onstart = () => setStatus("listening");
      rec.onresult = (e) => {
        let interimText = "";
        let finalText = "";
        for (let i = 0; i < e.results.length; i++) {
          const r = e.results[i];
          if (r.isFinal) finalText += r[0].transcript;
          else interimText += r[0].transcript;
        }
        finalRef.current = finalText.trim();
        setInterim((finalText + " " + interimText).trim());
      };
      rec.onerror = (e) => {
        const kind = mapSpeechError(e.error);
        errorRef.current = kind;
        if (kind !== "aborted") {
          setError(kind);
          setStatus("error");
        }
      };
      rec.onend = () => {
        recRef.current = null;
        if (errorRef.current && errorRef.current !== "aborted") return;
        if (cancelledRef.current) {
          setStatus("idle");
          return;
        }
        const text = finalRef.current;
        if (text) {
          setStatus("idle");
          onFinalRef.current(text);
        } else {
          setError("no-speech");
          setStatus("error");
        }
      };
      recRef.current = rec;
      try {
        setStatus("listening");
        rec.start();
      } catch {
        setError("unknown");
        setStatus("error");
      }
    },
    [Ctor],
  );

  const stop = useCallback(() => recRef.current?.stop(), []);
  const cancel = useCallback(() => {
    cancelledRef.current = true;
    recRef.current?.abort();
    setInterim("");
    setStatus(supported ? "idle" : "unsupported");
  }, [supported]);

  return { supported, status, interim, error, start, stop, cancel };
}

/** Best-effort early check: is the microphone permission already denied? */
export async function micPermissionState(): Promise<PermissionState | "unknown"> {
  try {
    const p = await navigator.permissions?.query({ name: "microphone" as PermissionName });
    return p?.state ?? "unknown";
  } catch {
    return "unknown";
  }
}

// ------------------------------------------------------------ speech output --

export function canSpeak(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

export function speak(text: string, lang = "en-IN"): void {
  if (!canSpeak()) return;
  try {
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text.replace(/−?₹([\d,]+(?:\.\d+)?)/g, "$1 rupees"));
    u.lang = lang;
    u.rate = 1;
    const voices = window.speechSynthesis.getVoices();
    const v = voices.find((x) => x.lang === lang) ?? voices.find((x) => x.lang.startsWith("en"));
    if (v) u.voice = v;
    window.speechSynthesis.speak(u);
  } catch {
    /* speech output is optional */
  }
}

export function stopSpeaking(): void {
  if (canSpeak()) window.speechSynthesis.cancel();
}
