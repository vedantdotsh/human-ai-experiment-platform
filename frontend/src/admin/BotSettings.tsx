import {
  BOT_INSTRUCTION_MAX,
  clampInstruction,
  instructionLength,
  normalizeBotSettings,
  type BotMessageLength,
  type BotModel,
  type BotReplySpeed,
  type BotSettings,
  type BotStance,
  type BotTalkativeness,
  type BotTone,
} from "./api";

type SelectKey = "talkativeness" | "tone" | "message_length" | "reply_speed" | "stance";

type Option<V extends string> = { value: V; label: string };

type SelectSpec<K extends SelectKey> = {
  key: K;
  label: string;
  help: string;
  options: readonly Option<BotSettings[K]>[];
};

const SELECT_FIELDS: readonly [
  SelectSpec<"talkativeness">,
  SelectSpec<"tone">,
  SelectSpec<"message_length">,
  SelectSpec<"reply_speed">,
  SelectSpec<"stance">,
] = [
  {
    key: "talkativeness",
    label: "Talkativeness",
    help: "How many messages each bot attempts per discussion.",
    options: [
      { value: "quiet", label: "Quiet" },
      { value: "normal", label: "Normal" },
      { value: "chatty", label: "Chatty" },
    ],
  },
  {
    key: "tone",
    label: "Tone",
    help: "Casual uses lower case and slang; plain is neutral; polite uses full words and capitals.",
    options: [
      { value: "casual", label: "Casual" },
      { value: "plain", label: "Plain" },
      { value: "polite", label: "Polite" },
    ],
  },
  {
    key: "message_length",
    label: "Message length",
    help: "Typical number of words per bot message.",
    options: [
      { value: "short", label: "Short" },
      { value: "mixed", label: "Mixed" },
      { value: "long", label: "Long" },
    ],
  },
  {
    key: "reply_speed",
    label: "Reply speed",
    help: "Thinking and typing delay before bots post.",
    options: [
      { value: "slow", label: "Slow" },
      { value: "normal", label: "Normal" },
      { value: "fast", label: "Fast" },
    ],
  },
  {
    key: "stance",
    label: "Stance",
    help: "How bots argue when choosing the Decision Maker.",
    options: [
      { value: "neutral", label: "Neutral" },
      { value: "pushes_self", label: "Pushes self" },
      { value: "backs_others", label: "Backs others" },
    ],
  },
];

const LABELS: {
  talkativeness: Record<BotTalkativeness, string>;
  tone: Record<BotTone, string>;
  message_length: Record<BotMessageLength, string>;
  reply_speed: Record<BotReplySpeed, string>;
  stance: Record<BotStance, string>;
} = {
  talkativeness: { quiet: "Quiet", normal: "Normal", chatty: "Chatty" },
  tone: { casual: "Casual", plain: "Plain", polite: "Polite" },
  message_length: { short: "Short", mixed: "Mixed", long: "Long" },
  reply_speed: { slow: "Slow", normal: "Normal", fast: "Fast" },
  stance: { neutral: "Neutral", pushes_self: "Pushes self", backs_others: "Backs others" },
};

export function modelLabel(model: string, models: readonly BotModel[] = []): string {
  if (model === "") return "Server default";
  if (model === "scripted") return "Scripted lines only";
  return models.find(entry => entry.id === model)?.label ?? model;
}

export function BotSettingsFields({
  value,
  onChange,
  disabled = false,
  layout = "stack",
  models = [],
  defaultModel = null,
}: {
  value: BotSettings;
  onChange: (next: BotSettings) => void;
  disabled?: boolean;
  layout?: "stack" | "grid";
  models?: readonly BotModel[];
  defaultModel?: string | null;
}) {
  const remaining = instructionLength(value.custom_instruction);
  const chosen = models.find(model => model.id === value.model);
  const usesModel = value.model === "" ? defaultModel !== null : value.model !== "scripted" && chosen?.available === true;
  return <div className={`admin-bot-fields is-${layout}`}>
    <div className="admin-bot-field">
      <label>
        <span>Model</span>
        <select
          value={value.model}
          disabled={disabled}
          onChange={event => onChange({ ...value, model: event.target.value })}
        >
          <option value="">Server default ({defaultModel ? modelLabel(defaultModel, models) : "scripted lines"})</option>
          <option value="scripted">Scripted lines only</option>
          {models.map(model => (
            <option key={model.id} value={model.id}>{model.label}{model.available ? "" : " (no key on server)"}</option>
          ))}
          {value.model !== "" && value.model !== "scripted" && !chosen && <option value={value.model}>{value.model}</option>}
        </select>
      </label>
      <p className="admin-field-help">{usesModel
        ? "Bots write their own replies with this language model."
        : <>Bots use built-in scripted lines. Add a model key under <a href="#/admin/settings">Settings</a>.</>}</p>
    </div>
    {SELECT_FIELDS.map(field => (
      <div className="admin-bot-field" key={field.key}>
        <label>
          <span>{field.label}</span>
          <select
            value={value[field.key]}
            disabled={disabled}
            onChange={event => onChange({ ...value, [field.key]: event.target.value as BotSettings[typeof field.key] })}
          >
            {field.options.map(option => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </label>
        <p className="admin-field-help">{field.help}</p>
      </div>
    ))}

    <div className="admin-bot-field admin-bot-check">
      <label className="admin-checkbox-label">
        <input
          type="checkbox"
          checked={value.typos}
          disabled={disabled}
          onChange={event => onChange({ ...value, typos: event.target.checked })}
        />
        <span>Occasional typos</span>
      </label>
      <p className="admin-field-help">Adds occasional small typing slips to bot messages.</p>
    </div>

    <div className="admin-bot-field admin-bot-instruction">
      <label>
        <span className="admin-label-row">
          <span>Custom instruction</span>
          <span className="admin-char-count" aria-live="polite">{remaining} / {BOT_INSTRUCTION_MAX}</span>
        </span>
        <textarea
          rows={3}
          placeholder="Optional extra guidance for bot replies"
          value={value.custom_instruction}
          disabled={disabled}
          onChange={event => onChange({ ...value, custom_instruction: clampInstruction(event.target.value) })}
        />
      </label>
      <p className="admin-field-help">Added to the model prompt. Only applies when a language model key is configured.</p>
    </div>
  </div>;
}

export function BotSettingsSummary({ bot }: { bot?: BotSettings | null }) {
  const settings = normalizeBotSettings(bot);
  const instruction = settings.custom_instruction.trim();
  return <div className="admin-bot-summary-wrap">
    <div className="admin-bot-summary-head">
      <span className="admin-eyebrow">Bot behaviour</span>
      {!bot && <span className="admin-muted">Defaults</span>}
    </div>
    <dl className="admin-bot-summary">
      <div><dt>Model</dt><dd>{modelLabel(settings.model)}</dd></div>
      <div><dt>Talkativeness</dt><dd>{LABELS.talkativeness[settings.talkativeness]}</dd></div>
      <div><dt>Tone</dt><dd>{LABELS.tone[settings.tone]}</dd></div>
      <div><dt>Message length</dt><dd>{LABELS.message_length[settings.message_length]}</dd></div>
      <div><dt>Reply speed</dt><dd>{LABELS.reply_speed[settings.reply_speed]}</dd></div>
      <div><dt>Stance</dt><dd>{LABELS.stance[settings.stance]}</dd></div>
      <div><dt>Typos</dt><dd>{settings.typos ? "On" : "Off"}</dd></div>
      <div className="admin-bot-summary-wide">
        <dt>Custom instruction</dt>
        <dd>{instruction || "None"}</dd>
      </div>
    </dl>
  </div>;
}
