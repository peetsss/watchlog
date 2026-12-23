import { Loader2 } from "lucide-react";
import { type FormEvent, useEffect, useId, useState } from "react";
import { ApiError } from "../lib/api";
import { Button } from "./Button";
import "./personal.css";

export function PersonalScoreEditor({
  movieTitle,
  initialScore,
  onSave,
  onCancel,
  cancelLabel = "Cancel",
}: {
  movieTitle: string;
  initialScore: number;
  onSave: (score: number) => Promise<void>;
  onCancel: () => void;
  cancelLabel?: string;
}) {
  const inputId = useId();
  const [value, setValue] = useState(initialScore);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setValue(initialScore);
  }, [initialScore]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError(null);
    try {
      await onSave(Number(value.toFixed(1)));
    } catch (saveError) {
      setError(
        saveError instanceof ApiError ? saveError.message : "Couldn't save your score. Try again.",
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="personal-score-editor" onSubmit={handleSubmit}>
      <div className="personal-score-head">
        <label htmlFor={inputId}>Your score</label>
        <output className="personal-score-value" htmlFor={inputId}>
          {value.toFixed(1)}
        </output>
      </div>
      <input
        id={inputId}
        className="personal-score-range"
        type="range"
        min={1}
        max={10}
        step={0.1}
        value={value}
        aria-label={`Score for ${movieTitle}`}
        aria-valuetext={`${value.toFixed(1)} out of 10`}
        onChange={(event) => setValue(Number(event.target.value))}
      />
      <div className="personal-score-scale" aria-hidden="true">
        {[1, 5, 10].map((mark) => (
          <span key={mark} style={{ left: `${((mark - 1) / 9) * 100}%` }}>
            {mark}
          </span>
        ))}
      </div>
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="personal-score-actions">
        <Button type="button" size="sm" variant="ghost" onClick={onCancel} disabled={saving}>
          {cancelLabel}
        </Button>
        <Button type="submit" size="sm" disabled={saving}>
          {saving ? (
            <>
              <Loader2 className="spin" size={14} aria-hidden="true" /> Saving…
            </>
          ) : (
            "Save score"
          )}
        </Button>
      </div>
    </form>
  );
}
