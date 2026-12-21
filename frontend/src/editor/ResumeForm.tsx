import type { ResumeBasics, ResumeData } from "../types/resume";

/** One entry of a JSON Resume array section (work/education/...). */
type Entry = Record<string, unknown>;

type SectionKey =
  | "work"
  | "education"
  | "projects"
  | "skills"
  | "awards"
  | "languages";

interface FieldSpec {
  key: string;
  label: string;
  placeholder?: string;
  /** Render a multi-line textarea instead of an input. */
  multiline?: boolean;
  /** Render an editable list of strings (JSON Resume `highlights`/`keywords`). */
  list?: boolean;
}

interface SectionSpec {
  key: SectionKey;
  title: string;
  hint: string;
  addLabel: string;
  fields: FieldSpec[];
  blank: Entry;
}

const INPUT_CLASS =
  "jp-input disabled:bg-white/[0.03] disabled:text-slate-400";

const TEXTAREA_CLASS =
  "jp-textarea disabled:bg-white/[0.03] disabled:text-slate-400";

const SECONDARY_BUTTON_CLASS =
  "jp-btn jp-btn-ghost jp-btn-sm shrink-0";

const SECTIONS: SectionSpec[] = [
  {
    key: "work",
    title: "工作经历",
    hint: "公司、职位、时间与主要成果",
    addLabel: "添加工作经历",
    fields: [
      { key: "name", label: "公司", placeholder: "某某科技" },
      { key: "position", label: "职位", placeholder: "算法工程师" },
      { key: "startDate", label: "开始时间", placeholder: "2022-03" },
      { key: "endDate", label: "结束时间", placeholder: "至今" },
      { key: "summary", label: "工作内容", placeholder: "负责……", multiline: true },
      { key: "highlights", label: "主要成果", placeholder: "把检索召回率提升 20%", list: true },
    ],
    blank: {
      name: "",
      position: "",
      startDate: "",
      endDate: "",
      summary: "",
      highlights: [],
    },
  },
  {
    key: "education",
    title: "教育经历",
    hint: "学校、专业与学历",
    addLabel: "添加教育经历",
    fields: [
      { key: "institution", label: "学校", placeholder: "某某大学" },
      { key: "area", label: "专业", placeholder: "计算机科学" },
      { key: "studyType", label: "学历", placeholder: "硕士" },
      { key: "startDate", label: "开始时间", placeholder: "2018-09" },
      { key: "endDate", label: "结束时间", placeholder: "2021-06" },
    ],
    blank: {
      institution: "",
      area: "",
      studyType: "",
      startDate: "",
      endDate: "",
    },
  },
  {
    key: "projects",
    title: "项目经历",
    hint: "项目名称、描述与亮点",
    addLabel: "添加项目",
    fields: [
      { key: "name", label: "项目名称", placeholder: "JobPilot" },
      { key: "description", label: "项目描述", placeholder: "做了什么、用了什么技术", multiline: true },
      { key: "highlights", label: "项目亮点", placeholder: "自动投递效率提升 3 倍", list: true },
    ],
    blank: { name: "", description: "", highlights: [] },
  },
  {
    key: "skills",
    title: "技能",
    hint: "技能名称与关键词",
    addLabel: "添加技能",
    fields: [
      { key: "name", label: "技能", placeholder: "后端开发" },
      { key: "level", label: "熟练程度", placeholder: "精通 / 熟练 / 了解" },
      { key: "keywords", label: "关键词", placeholder: "Python", list: true },
    ],
    blank: { name: "", level: "", keywords: [] },
  },
  {
    key: "awards",
    title: "荣誉奖项",
    hint: "奖项名称、颁发机构与时间",
    addLabel: "添加荣誉",
    fields: [
      { key: "title", label: "奖项名称", placeholder: "优秀毕业生" },
      { key: "awarder", label: "颁发机构", placeholder: "某某大学" },
      { key: "date", label: "获奖时间", placeholder: "2021-06" },
      { key: "summary", label: "说明", placeholder: "获奖原因……", multiline: true },
    ],
    blank: { title: "", awarder: "", date: "", summary: "" },
  },
  {
    key: "languages",
    title: "语言能力",
    hint: "语言与熟练程度",
    addLabel: "添加语言",
    fields: [
      { key: "language", label: "语言", placeholder: "英语" },
      { key: "fluency", label: "熟练程度", placeholder: "CET-6 / 流利" },
    ],
    blank: { language: "", fluency: "" },
  },
];

function readString(entry: Entry, key: string): string {
  const value = entry[key];
  return typeof value === "string" ? value : "";
}

function readList(entry: Entry, key: string): string[] {
  const value = entry[key];
  if (!Array.isArray(value)) {
    return [];
  }
  return value.filter((item): item is string => typeof item === "string");
}

function writeString(entry: Entry, key: string, value: string): Entry {
  return { ...entry, [key]: value };
}

function writeList(entry: Entry, key: string, value: string[]): Entry {
  return { ...entry, [key]: value };
}

interface TextFieldProps {
  label: string;
  value: string;
  placeholder?: string;
  readOnly: boolean;
  onChange: (value: string) => void;
}

function TextField({ label, value, placeholder, readOnly, onChange }: TextFieldProps) {
  return (
    <label className="block">
      <span className="jp-label">{label}</span>
      <input
        type="text"
        value={value}
        placeholder={placeholder}
        disabled={readOnly}
        onChange={(event) => onChange(event.target.value)}
        className={INPUT_CLASS}
      />
    </label>
  );
}

interface StringListEditorProps {
  values: string[];
  placeholder?: string;
  readOnly: boolean;
  onChange: (values: string[]) => void;
}

function StringListEditor({
  values,
  placeholder,
  readOnly,
  onChange,
}: StringListEditorProps) {
  return (
    <div className="space-y-2">
      {values.map((value, index) => (
        <div key={index} className="flex items-center gap-2">
          <input
            type="text"
            value={value}
            placeholder={placeholder}
            disabled={readOnly}
            onChange={(event) =>
              onChange(
                values.map((item, itemIndex) =>
                  itemIndex === index ? event.target.value : item,
                ),
              )
            }
            className={INPUT_CLASS}
          />
          <button
            type="button"
            disabled={readOnly}
            onClick={() => onChange(values.filter((_, itemIndex) => itemIndex !== index))}
            className={SECONDARY_BUTTON_CLASS}
          >
            删除
          </button>
        </div>
      ))}
      <button
        type="button"
        disabled={readOnly}
        onClick={() => onChange([...values, ""])}
        className={SECONDARY_BUTTON_CLASS}
      >
        + 添加一条
      </button>
    </div>
  );
}

interface EntryFieldProps {
  field: FieldSpec;
  entry: Entry;
  readOnly: boolean;
  onEntryChange: (entry: Entry) => void;
}

function EntryField({ field, entry, readOnly, onEntryChange }: EntryFieldProps) {
  const label = (
    <span className="jp-label">{field.label}</span>
  );

  if (field.list) {
    return (
      <div className="sm:col-span-2">
        {label}
        <StringListEditor
          values={readList(entry, field.key)}
          placeholder={field.placeholder}
          readOnly={readOnly}
          onChange={(values) => onEntryChange(writeList(entry, field.key, values))}
        />
      </div>
    );
  }

  if (field.multiline) {
    return (
      <label className="block sm:col-span-2">
        {label}
        <textarea
          rows={3}
          value={readString(entry, field.key)}
          placeholder={field.placeholder}
          disabled={readOnly}
          onChange={(event) =>
            onEntryChange(writeString(entry, field.key, event.target.value))
          }
          className={TEXTAREA_CLASS}
        />
      </label>
    );
  }

  return (
    <TextField
      label={field.label}
      value={readString(entry, field.key)}
      placeholder={field.placeholder}
      readOnly={readOnly}
      onChange={(value) => onEntryChange(writeString(entry, field.key, value))}
    />
  );
}

interface RepeatableSectionProps {
  section: SectionSpec;
  items: Entry[];
  readOnly: boolean;
  onChange: (items: Entry[]) => void;
}

function RepeatableSection({
  section,
  items,
  readOnly,
  onChange,
}: RepeatableSectionProps) {
  return (
    <section className="jp-card p-5">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="font-display text-base font-bold tracking-tight text-white">{section.title}</h2>
          <p className="mt-0.5 text-xs text-slate-400">{section.hint}</p>
        </div>
        <button
          type="button"
          disabled={readOnly}
          onClick={() => onChange([...items, { ...section.blank }])}
          className="jp-btn jp-btn-ghost jp-btn-sm"
        >
          + {section.addLabel}
        </button>
      </div>

      {items.length === 0 ? (
        <p className="rounded-xl border border-dashed border-white/10 px-3 py-5 text-center text-xs text-slate-400">
          暂无内容，点击右上角添加。
        </p>
      ) : (
        <div className="space-y-4">
          {items.map((entry, index) => (
            <div
              key={index}
              className="rounded-xl border border-white/10 bg-white/5 p-3.5"
            >
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-medium text-slate-400">第 {index + 1} 项</span>
                <button
                  type="button"
                  disabled={readOnly}
                  onClick={() => onChange(items.filter((_, itemIndex) => itemIndex !== index))}
                  className="text-xs text-slate-400 underline-offset-2 transition hover:text-rose hover:underline disabled:opacity-50"
                >
                  删除本项
                </button>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {section.fields.map((field) => (
                  <EntryField
                    key={field.key}
                    field={field}
                    entry={entry}
                    readOnly={readOnly}
                    onEntryChange={(nextEntry) =>
                      onChange(
                        items.map((item, itemIndex) =>
                          itemIndex === index ? nextEntry : item,
                        ),
                      )
                    }
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export interface ResumeFormProps {
  /** The complete document: every autosave sends this whole value back. */
  data: ResumeData;
  onChange: (next: ResumeData) => void;
  /** Lock every control, e.g. after a 409 until the page is reloaded. */
  readOnly?: boolean;
}

/**
 * Sectioned editor for a full JSON Resume document.
 *
 * Each change emits a brand-new `ResumeData` that preserves every key the form
 * does not know about, because the backend PATCH replaces `data` wholesale.
 */
export default function ResumeForm({ data, onChange, readOnly = false }: ResumeFormProps) {
  // A loaded document may still be missing `basics` (or extra basics keys), so
  // merge it over the blank shape and keep anything else untouched.
  const rawBasics = data.basics as Partial<ResumeBasics> | undefined;
  const basics: ResumeBasics = {
    name: "",
    headline: "",
    email: "",
    phone: "",
    location: "",
    ...rawBasics,
  };
  const summary = typeof data.summary === "string" ? data.summary : "";

  function updateBasics(patch: Partial<ResumeBasics>): void {
    onChange({ ...data, basics: { ...basics, ...patch } });
  }

  function sectionItems(key: SectionKey): Entry[] {
    const value = data[key];
    if (!Array.isArray(value)) {
      return [];
    }
    return value.map((item) =>
      item !== null && typeof item === "object" ? (item as Entry) : {},
    );
  }

  function updateSection(key: SectionKey, items: Entry[]): void {
    const next: ResumeData = { ...data };
    next[key] = items;
    onChange(next);
  }

  return (
    <div className="space-y-4">
      <section className="jp-card p-5">
        <h2 className="font-display text-base font-bold tracking-tight text-white">基本信息</h2>
        <p className="mt-0.5 text-xs text-slate-400">姓名、标题与联系方式</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <TextField
            label="姓名"
            value={basics.name}
            placeholder="张三"
            readOnly={readOnly}
            onChange={(value) => updateBasics({ name: value })}
          />
          <TextField
            label="一句话标题"
            value={basics.headline}
            placeholder="AI 应用工程师"
            readOnly={readOnly}
            onChange={(value) => updateBasics({ headline: value })}
          />
          <TextField
            label="邮箱"
            value={basics.email}
            placeholder="you@example.com"
            readOnly={readOnly}
            onChange={(value) => updateBasics({ email: value })}
          />
          <TextField
            label="电话"
            value={basics.phone}
            placeholder="138-0000-0000"
            readOnly={readOnly}
            onChange={(value) => updateBasics({ phone: value })}
          />
          <TextField
            label="所在地"
            value={basics.location}
            placeholder="上海"
            readOnly={readOnly}
            onChange={(value) => updateBasics({ location: value })}
          />
        </div>
      </section>

      <section className="jp-card p-5">
        <h2 className="font-display text-base font-bold tracking-tight text-white">个人简介</h2>
        <p className="mt-0.5 text-xs text-slate-400">两三句话概括你的方向与优势</p>
        <label className="mt-3 block">
          <span className="jp-label">简介</span>
          <textarea
            rows={4}
            value={summary}
            placeholder="例如：5 年后端经验，专注检索与推荐系统。"
            disabled={readOnly}
            onChange={(event) => onChange({ ...data, summary: event.target.value })}
            className={TEXTAREA_CLASS}
          />
        </label>
      </section>

      {SECTIONS.map((section) => (
        <RepeatableSection
          key={section.key}
          section={section}
          items={sectionItems(section.key)}
          readOnly={readOnly}
          onChange={(items) => updateSection(section.key, items)}
        />
      ))}
    </div>
  );
}
