export type Role = "admin" | "student";
export type Status = "draft" | "published";
export type StageKey = "prelims" | "mains";
export type NoteKind = "comprehensive" | "prelims" | "mains";

export interface User {
  id: number;
  email: string;
  display_name: string;
  role: Role;
}

export interface TrackRef {
  id: number;
  commission: string;
  commission_name: string;
  group: string;
  group_name: string;
  label: string;
  status?: "draft" | "published"; // draft: hidden from students (admins see it)
}

export interface CatalogTrack extends TrackRef {
  tagline: string;
  has_content: boolean;
}

export interface Commission {
  id: number;
  slug: string;
  short_name: string;
  name: string;
  description: string;
  status: Status; // "draft" = hidden from students (admins only ever receive those)
  theme: string; // colour palette of its card ("" = automatic)
  order: number;
  tracks: CatalogTrack[];
}

export interface TrackDetail extends TrackRef {
  tagline: string;
  commission_full_name: string;
  siblings: TrackRef[];
}

interface NodeBase {
  id: number;
  code: string;
  title: string;
  order: number;
  status: Status;
}
export interface MicroThemeNode extends NodeBase {
  priority: "" | "core" | "important" | "supporting";
  estimated_minutes: number | null;
  is_dual_stage: boolean;
  note_kinds: NoteKind[];
  question_count: number;
  studied: boolean;
  state?: TopicState;
  due?: string | null;
}
export interface TopicNode extends NodeBase {
  micro_themes: MicroThemeNode[];
}
export interface SubjectNode extends NodeBase {
  look: string; // icon / colour / 3D scene ("" = guessed from the title)
  topics: TopicNode[];
}
export interface PaperNode extends NodeBase {
  stage: StageKey;
  /** "" = the track's general syllabus; otherwise the Notes module whose own syllabus this paper is part of */
  notes_kind: NoteKind | "";
  description: string;
  subjects: SubjectNode[];
}
export interface SyllabusTree {
  track: TrackRef;
  /** which syllabus this is: "" (general) or the Notes module asked for with ?notes= */
  notes_kind: NoteKind | "";
  /** the Notes modules of this track that have a syllabus of their own */
  notes_syllabi: NoteKind[];
  papers: PaperNode[];
}

export interface PaperCoverage {
  id: number;
  code: string;
  title: string;
  stage: StageKey;
  status: Status;
  micro_themes: number;
  covered: number;
  coverage_pct: number;
  studied: number;
  studied_pct: number;
  prelims_questions: number;
  mains_questions: number;
}
export interface Coverage {
  track: TrackRef;
  micro_themes: number;
  published_micro_themes: number;
  covered_micro_themes: number;
  coverage_pct: number;
  studied_micro_themes: number;
  studied_pct: number;
  prelims_questions: number;
  mains_questions: number;
  materials: number;
  has_content: boolean;
  draft_micro_themes?: number;
  draft_questions?: number;
  papers?: PaperCoverage[];
}

export type RichDoc = { type: "doc"; content?: RichNode[] };
export interface RichNode {
  type: string;
  attrs?: Record<string, unknown>;
  content?: RichNode[];
  text?: string;
  marks?: { type: string; attrs?: Record<string, unknown> }[];
}

export interface MtRef {
  id: number;
  code: string;
  title: string;
  topic: { id: number; title: string };
  subject: { id: number; title: string };
  paper: { id: number; title: string; stage: StageKey };
}

export interface Question {
  id: number;
  stage: StageKey;
  year: number;
  paper_label: string;
  question_no: number;
  text: string;
  options: { key: "A" | "B" | "C" | "D"; text: string }[] | null;
  correct_option: string;
  explanation: string;
  directive: string;
  marks: number | null;
  model_answer: RichDoc | Record<string, never>;
  keywords: string;
  tags: string[];
  micro_theme: MtRef | null;
  status: Status;
  mine?: Mine | null; // the signed-in student's own record on this question
}

/** A student's own record on a question: their last answer, a bookmark, a Mains draft. */
export interface Mine {
  chosen: string | null;
  correct: boolean | null;
  attempts: number;
  bookmarked: boolean;
  draft_words: number;
  self_score: number | null;
}

/** A student's state on a section (null: not started). Completed sections come due for revision. */
export type TopicState = "studying" | "completed" | "attention" | null;

export interface Paginated<T> {
  count: number;
  page: number;
  num_pages: number;
  page_size: number;
  results: T[];
}

export interface Facets {
  total: number;
  years: number[];
  paper_labels: string[];
  tags: { tags__slug: string; tags__name: string; n: number }[];
}

export interface Material {
  id: number;
  track: number;
  track_info: TrackRef;
  category: NoteKind;
  title: string;
  description: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  paper: number | null;
  subject: number | null;
  topic: number | null;
  micro_theme: number | null;
  mapping: { level: string; code?: string; crumbs: string[] } | null;
  status: Status;
  created_at: string;
  updated_at: string;
}

export interface Note {
  id: number;
  kind: NoteKind;
  body: RichDoc;
  status: Status;
  updated_at: string;
}

export interface MicroThemeDetail {
  track: TrackRef;
  micro_theme: {
    id: number;
    code: string;
    title: string;
    status: Status;
    priority: string;
    estimated_minutes: number | null;
    is_dual_stage: boolean;
  };
  breadcrumb: {
    paper: { id: number; title: string; stage: StageKey; code: string; notes_kind?: NoteKind | "" };
    subject: { id: number; title: string; look?: string };
    topic: { id: number; title: string };
  };
  notes: Partial<Record<NoteKind, Note>>;
  videos: { id: number; title: string; url: string }[];
  glossary: { id: number; term: string; definition: string }[];
  questions: Question[];
  materials: Material[];
  studied: boolean;
  prev: { id: number; code: string; title: string } | null;
  next: { id: number; code: string; title: string } | null;
  position: { index: number; total: number };
}

export interface SearchGroup {
  type: string;
  label: string;
  items: {
    id?: number;
    commission: string;
    group: string;
    code?: string;
    kind?: NoteKind;
    stage?: StageKey;
    track_label: string;
    title: string;
    snippet: string;
    /** which syllabus a topic belongs to: "General syllabus" or a Notes module's */
    syllabus?: string;
    notes_kind?: NoteKind;
    subject_id?: number;
    mt_id?: number;
  }[];
}

export const NOTE_KINDS: { key: NoteKind; label: string; blurb: string }[] = [
  { key: "comprehensive", label: "Detailed Notes", blurb: "Complete syllabus-linked reference notes" },
  { key: "prelims", label: "Prelims Notes", blurb: "Concise, fact-focused revision notes per micro-theme" },
  { key: "mains", label: "Mains Notes", blurb: "Condensed analytical notes & answer frameworks" },
];

export interface NoteKindInfo {
  key: NoteKind;
  label: string;
  blurb: string;
  enabled: boolean;
  /** kept to admins: students see none of it (Manage → Site settings) */
  admin_only?: boolean;
}

/** Site-wide choices made in Manage → Site settings (GET /api/site/). */
/** The looks of the site: the Living Universe, the night sky, or the classic worlds. */
export type Skin = "living" | "sky" | "classic";

export interface Site {
  focus: string | null; // slug of the one exam the platform is dedicated to, if any
  focus_name: string;
  hero_eyebrow: string;
  hero_lead: string;
  note_kinds: NoteKindInfo[];
  reader_font: "sans" | "serif";
  reader_size: number;
  show_codes: boolean;
  show_contents: boolean;
  backdrops: boolean;
  skin: Skin; // the look of the whole site (Manage → Site settings)
  study_tools: boolean; // dashboard, recorded answers, Keep, answer writing, topic status and its PYQs
}

/** How a topic can be presented; "" lets the site guess from the topic's name. */
export const LOOKS = [
  { key: "", label: "Automatic (from the name)" },
  { key: "history", label: "History" },
  { key: "geography", label: "Geography" },
  { key: "polity", label: "Polity" },
  { key: "economy", label: "Economy" },
  { key: "science", label: "Science" },
  { key: "environment", label: "Environment" },
  { key: "general", label: "General" },
];
