import { Play, Square, Volume2, VolumeX } from "lucide-react";
import { PLAYBACK_RATES, rateLabel, type VoiceReplies } from "../lib/voiceReplies";

/** Compact controls for spoken replies: on/off, playback speed, stop / replay. */
export default function VoiceControls({ voice }: { voice: VoiceReplies }) {
  if (!voice.supported) {
    return <p className="voice-note">Spoken replies aren't available in this browser — answers are shown on screen.</p>;
  }
  return (
    <div className="voice-controls">
      <button
        type="button"
        className="vc-toggle"
        aria-pressed={voice.enabled}
        onClick={() => voice.setEnabled(!voice.enabled)}
        title={voice.enabled ? "Turn off spoken replies" : "Turn on spoken replies"}
      >
        {voice.enabled ? <Volume2 size={16} /> : <VolumeX size={16} />}
        <span>{voice.enabled ? "Replies on" : "Replies off"}</span>
      </button>
      {voice.enabled && (
        <>
          <div className="vc-speed" role="radiogroup" aria-label="Reply speed">
            {PLAYBACK_RATES.map((r) => (
              <button
                key={r}
                type="button"
                role="radio"
                aria-checked={voice.rate === r}
                aria-label={`Speak replies at ${rateLabel(r)} speed`}
                onClick={() => voice.setRate(r)}
              >
                {rateLabel(r)}
              </button>
            ))}
          </div>
          {voice.speaking ? (
            <button type="button" className="vc-play is-speaking" onClick={voice.stop} aria-label="Stop the spoken reply">
              <Square size={12} fill="currentColor" /> Stop
            </button>
          ) : (
            <button type="button" className="vc-play" onClick={voice.replay} disabled={!voice.lastText} aria-label="Replay the last spoken reply">
              <Play size={13} fill="currentColor" /> Replay
            </button>
          )}
        </>
      )}
      {voice.error && (
        <p className="voice-note" role="status">
          {voice.error}
        </p>
      )}
    </div>
  );
}
