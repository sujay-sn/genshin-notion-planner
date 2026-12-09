import { useId, useMemo, useState } from "react";
import type { CharacterEntrySnapshot, CharacterSettingsInput } from "../types/snapshot.ts";
import { usePlanner } from "../app/PlannerData.tsx";
import {
  characterSettingsDraft,
  findCharacterSettings,
  sameCharacterSettings,
  settingsTakeEffectNote,
} from "../lib/settings.ts";

type SaveState = "idle" | "saving" | "saved" | "error";

function Switch({
  label,
  hint,
  checked,
  onChange,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  const hintId = useId();
  return (
    <label className="switch-row">
      <span className="switch-text">
        <span className="switch-label">{label}</span>
        {hint ? (
          <span id={hintId} className="switch-hint">
            {hint}
          </span>
        ) : null}
      </span>
      <input
        type="checkbox"
        role="switch"
        className="switch"
        checked={checked}
        aria-describedby={hint ? hintId : undefined}
        onChange={(e) => onChange(e.target.checked)}
      />
    </label>
  );
}

function NumberField({
  label,
  value,
  min,
  max,
  placeholder,
  onChange,
}: {
  label: string;
  value: number | null;
  min: number;
  max: number;
  placeholder?: string;
  onChange: (next: number | null) => void;
}) {
  return (
    <label className="number-field">
      <span>{label}</span>
      <input
        type="number"
        inputMode="numeric"
        className="field"
        min={min}
        max={max}
        step={1}
        placeholder={placeholder}
        value={value ?? ""}
        onChange={(e) => {
          const raw = e.target.value.trim();
          if (raw === "") return onChange(null);
          const parsed = Math.round(Number(raw));
          if (Number.isFinite(parsed)) onChange(Math.min(max, Math.max(min, parsed)));
        }}
      />
    </label>
  );
}

function autoSummary(char: CharacterEntrySnapshot): string {
  const rec = char.recommendation;
  if (!char.building) return "Auto-pilot isn't building this character right now.";
  const parts = [`Auto-pilot is building this character${char.priority ? ` at priority ${char.priority}` : ""}`];
  const t = rec?.target_talents;
  const targets = [
    rec?.target_level ? `level ${rec.target_level}` : null,
    t && (t.normal || t.skill || t.burst)
      ? `talents ${t.normal ?? "–"} / ${t.skill ?? "–"} / ${t.burst ?? "–"}`
      : null,
  ].filter(Boolean);
  return `${parts[0]}${targets.length > 0 ? `, aiming for ${targets.join(" and ")}` : ""}.`;
}

/**
 * The character's settings, stored in D1 (M13). Auto-pilot owns building, priority and the
 * targets until "Set this build myself" is on; "Ascended at cap" always applies.
 */
export function BuildSettingsPanel({ char }: { char: CharacterEntrySnapshot }) {
  const { settings, readOnly, updateCharacterSettings } = usePlanner();
  const saved = findCharacterSettings(settings, char.hoyo_id);
  const baseline = useMemo(() => characterSettingsDraft(char, saved), [char, saved]);
  const [draft, setDraft] = useState<CharacterSettingsInput>(baseline);
  const [shownBaseline, setShownBaseline] = useState(baseline);
  const [state, setState] = useState<SaveState>("idle");

  // A new character, or fresh settings from the server, resets the form.
  if (!sameCharacterSettings(baseline, shownBaseline)) {
    setShownBaseline(baseline);
    setDraft(baseline);
  }

  if (char.hoyo_id === null) return null;
  const hoyoId = char.hoyo_id;
  const dirty = !sameCharacterSettings(draft, baseline);
  const atCap = char.roster?.ascension_ambiguous === true;
  const set = (patch: Partial<CharacterSettingsInput>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setState("idle");
  };

  async function save() {
    setState("saving");
    const ok = await updateCharacterSettings(hoyoId, draft);
    setState(ok ? "saved" : "error");
  }

  return (
    <section className="panel settings-panel" aria-labelledby="settings-heading">
      <div className="panel-title-row">
        <h2 id="settings-heading">Build settings</h2>
        {saved && !dirty ? <span className="muted settings-saved">Saved in the app</span> : null}
      </div>

      {readOnly ? <p className="muted">The demo is read-only, so settings can't be changed here.</p> : null}

      <fieldset className="settings-form" disabled={readOnly || state === "saving"}>
        <legend className="visually-hidden">Build settings for {char.name}</legend>
        <Switch
          label="Set this build myself"
          hint="Turns auto-pilot off for this character, so you choose whether it's built, its priority and its targets."
          checked={draft.manual_override}
          onChange={(next) => set({ manual_override: next })}
        />

        {draft.manual_override ? (
          <div className="settings-manual">
            <Switch label="Building" checked={draft.building} onChange={(next) => set({ building: next })} />
            <div className="settings-grid">
              <NumberField
                label="Priority"
                value={draft.priority}
                min={1}
                max={99}
                placeholder="1 = first"
                onChange={(next) => set({ priority: next })}
              />
              <NumberField
                label="Target level"
                value={draft.target_level}
                min={1}
                max={90}
                placeholder="Auto"
                onChange={(next) => set({ target_level: next })}
              />
              <NumberField
                label="Normal attack"
                value={draft.target_normal}
                min={1}
                max={10}
                placeholder="Auto"
                onChange={(next) => set({ target_normal: next })}
              />
              <NumberField
                label="Skill"
                value={draft.target_skill}
                min={1}
                max={10}
                placeholder="Auto"
                onChange={(next) => set({ target_skill: next })}
              />
              <NumberField
                label="Burst"
                value={draft.target_burst}
                min={1}
                max={10}
                placeholder="Auto"
                onChange={(next) => set({ target_burst: next })}
              />
            </div>
            <p className="settings-hint muted">Leave a target empty to keep auto-pilot's value for it.</p>
          </div>
        ) : (
          <p className="settings-auto muted">{autoSummary(char)}</p>
        )}

        {atCap ? (
          <Switch
            label={`Already ascended at level ${char.roster?.level ?? ""}`}
            hint="HoYoLAB doesn't report ascension. Turn this on if you've ascended past this cap, so the planner doesn't count that ascension's materials."
            checked={draft.ascended_at_cap}
            onChange={(next) => set({ ascended_at_cap: next })}
          />
        ) : null}
      </fieldset>

      {!readOnly ? (
        <div className="settings-actions">
          <button
            type="button"
            className="button"
            disabled={!dirty || state === "saving"}
            onClick={() => void save()}
          >
            {state === "saving" ? "Saving…" : "Save changes"}
          </button>
          {dirty ? (
            <button
              type="button"
              className="button button-quiet"
              onClick={() => {
                setDraft(baseline);
                setState("idle");
              }}
            >
              Undo
            </button>
          ) : null}
          <p className="settings-status" role="status">
            {state === "saved"
              ? settingsTakeEffectNote()
              : state === "error"
                ? "Couldn't save. Check that the planner API is running, then try again."
                : ""}
          </p>
        </div>
      ) : null}
    </section>
  );
}
