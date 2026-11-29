import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { mapSpeechError, useSpeechRecognition } from "../lib/speech";
import { FakeRecognition, installRecognition } from "./fakeRecognition";

describe("useSpeechRecognition", () => {
  it("reports unsupported when the browser has no SpeechRecognition", () => {
    const { result } = renderHook(() => useSpeechRecognition(() => {}));
    expect(result.current.supported).toBe(false);
    expect(result.current.status).toBe("unsupported");
    act(() => result.current.start("en-IN"));
    expect(result.current.status).toBe("unsupported");
  });

  it("goes idle → listening → delivers the final transcript", () => {
    installRecognition();
    const onFinal = vi.fn();
    const { result } = renderHook(() => useSpeechRecognition(onFinal));
    expect(result.current.status).toBe("idle");
    act(() => result.current.start("en-IN"));
    expect(result.current.status).toBe("listening");
    expect(FakeRecognition.last!.lang).toBe("en-IN");
    act(() => FakeRecognition.last!.speak("Ramesh took 250", false));
    expect(result.current.interim).toBe("Ramesh took 250");
    expect(onFinal).not.toHaveBeenCalled();
    act(() => FakeRecognition.last!.speak("Ramesh took 250 on credit", true));
    act(() => FakeRecognition.last!.stop());
    expect(onFinal).toHaveBeenCalledWith("Ramesh took 250 on credit");
    expect(result.current.status).toBe("idle");
  });

  it("uses the selected recognition language", () => {
    installRecognition();
    const { result } = renderHook(() => useSpeechRecognition(() => {}));
    act(() => result.current.start("kn-IN"));
    expect(FakeRecognition.last!.lang).toBe("kn-IN");
  });

  it("surfaces permission denial as an error and never fabricates a transcript", () => {
    installRecognition();
    const onFinal = vi.fn();
    const { result } = renderHook(() => useSpeechRecognition(onFinal));
    act(() => result.current.start("en-IN"));
    act(() => FakeRecognition.last!.fail("not-allowed"));
    expect(result.current.status).toBe("error");
    expect(result.current.error).toBe("permission-denied");
    expect(onFinal).not.toHaveBeenCalled();
  });

  it("treats silence as a retryable no-speech error", () => {
    installRecognition();
    const onFinal = vi.fn();
    const { result } = renderHook(() => useSpeechRecognition(onFinal));
    act(() => result.current.start("en-IN"));
    act(() => FakeRecognition.last!.stop());
    expect(result.current.error).toBe("no-speech");
    expect(onFinal).not.toHaveBeenCalled();
    act(() => result.current.start("en-IN")); // retry works
    expect(result.current.status).toBe("listening");
    expect(result.current.error).toBeNull();
  });

  it("cancel returns to idle without delivering anything", () => {
    installRecognition();
    const onFinal = vi.fn();
    const { result } = renderHook(() => useSpeechRecognition(onFinal));
    act(() => result.current.start("en-IN"));
    act(() => FakeRecognition.last!.speak("half a sentence", true));
    act(() => result.current.cancel());
    expect(result.current.status).toBe("idle");
    expect(onFinal).not.toHaveBeenCalled();
  });

  it("maps browser error codes", () => {
    expect(mapSpeechError("not-allowed")).toBe("permission-denied");
    expect(mapSpeechError("service-not-allowed")).toBe("permission-denied");
    expect(mapSpeechError("audio-capture")).toBe("no-microphone");
    expect(mapSpeechError("network")).toBe("network");
    expect(mapSpeechError("weird")).toBe("unknown");
  });
});
