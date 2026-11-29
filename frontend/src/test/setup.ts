import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  delete (window as any).SpeechRecognition;
  delete (window as any).webkitSpeechRecognition;
  localStorage.clear();
});

// jsdom lacks these
Element.prototype.scrollIntoView = function () {};
if (!(HTMLDialogElement.prototype as any).showModal) {
  (HTMLDialogElement.prototype as any).showModal = function () {
    this.open = true;
  };
  (HTMLDialogElement.prototype as any).close = function () {
    this.open = false;
  };
}
