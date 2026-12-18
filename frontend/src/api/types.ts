export type Role = "administrator" | "user";

export interface User {
  id: number;
  public_id: string;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  display_name: string;
  job_title: string;
  department: string;
  role: Role;
  is_administrator: boolean;
  is_active: boolean;
  full_display_name: string;
  must_change_password: boolean;
  date_joined: string;
  last_login: string | null;
  password_changed_at: string | null;
}

export interface UserSettings {
  theme: "light" | "dark" | "system";
  grammar_check_enabled: boolean;
  spell_check_enabled: boolean;
  sentence_prediction_enabled: boolean;
  next_word_prediction_enabled: boolean;
  style_suggestions_enabled: boolean;
  show_ai_indicator: boolean;
  ai_panel_open: boolean;
  autosave_interval_seconds: number | null;
  default_font_family: string;
  default_font_size: number;
  language: string;
  personal_dictionary: string[];
  updated_at?: string;
}

export interface UserRef {
  id: number;
  username: string;
  name: string;
}

export interface PageNumbers {
  enabled: boolean;
  position: "header" | "footer";
  alignment: "left" | "center" | "right";
  format: string;
}

export interface Layout {
  pageSize: "A3" | "A4" | "A5" | "Letter" | "Legal" | "Executive" | "B5";
  orientation: "portrait" | "landscape";
  margins: { top: number; right: number; bottom: number; left: number };
  columns: number;
  header: string;
  footer: string;
  pageNumbers: PageNumbers;
  differentFirstPage: boolean;
  defaultFont?: { family: string; size: number };
}

export type Permission = "owner" | "edit" | "view";

export interface DocumentSummary {
  id: string;
  name: string;
  created_by: UserRef;
  created_at: string;
  modified_at: string;
  last_modified_by: UserRef | null;
  file_size: number;
  current_version: number;
  revision: number;
  source_filename: string;
  is_deleted: boolean;
  deleted_at: string | null;
  permission: Permission;
  word_count: number;
  last_opened_at: string | null;
  shared: boolean;
}

export interface ImportWarning {
  feature: string;
  count: number;
  detail: string;
}

export interface DocumentDetail extends DocumentSummary {
  html: string;
  layout: Layout;
  character_count: number;
  import_warnings: ImportWarning[];
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface Version {
  id: string;
  version_number: number;
  kind: "created" | "manual" | "autosave" | "import" | "restore" | "save_as";
  label: string;
  word_count: number;
  size: number;
  created_by: UserRef | null;
  created_at: string;
  html?: string;
  layout?: Layout;
}

export interface Share {
  id: number;
  shared_with: UserRef;
  permission: "view" | "edit";
  shared_by: UserRef | null;
  created_at: string;
}

export interface SaveResult {
  revision: number;
  current_version: number;
  modified_at: string;
  file_size: number;
  version_created: number | null;
}

export type IssueType = "spelling" | "grammar" | "style";

export interface AIIssue {
  id: string;
  start: number;
  end: number;
  type: IssueType;
  rule: string;
  original: string;
  message: string;
  /** Short card heading, e.g. "Add an article" or "Improve your text". */
  title?: string;
  explanation: string;
  replacements: string[];
  sentence: string;
  corrected_sentence: string;
  source: string;
}

export interface ProofreadResult {
  id: string;
  issues: AIIssue[];
  /** Set when the local AI server failed; the instant checks still apply. */
  error?: string;
}

export interface NextWord {
  word: string;
  insert: string;
  score: number;
}

export interface Prediction {
  next_words: NextWord[];
  completion: string;
  alternatives: string[];
  source: "llm" | "ngram" | "none" | "error";
  partial: string;
}

export type AssistOperation =
  | "correct_grammar" | "improve" | "rewrite" | "professional" | "simplify" | "expand" | "summarize"
  | "continue" | "translate" | "change_tone" | "explain";

export interface AssistResult {
  result: string;
  provider: string;
  operation: AssistOperation;
  notice?: string;
  cached?: boolean;
  elapsed_ms?: number;
}

export interface PublicConfig {
  ai_provider: string;
  ai_model: string;
  grammar_check_enabled: boolean;
  spell_check_enabled: boolean;
  style_suggestions_enabled: boolean;
  sentence_prediction_enabled: boolean;
  next_word_prediction_enabled: boolean;
  ai_assistant_enabled: boolean;
  ai_indicator_enabled: boolean;
  ai_debounce_ms: number;
  prediction_debounce_ms: number;
  autosave_interval_seconds: number;
  max_upload_mb: number;
  languages: string[];
  llm_configured: boolean;
  translation_provider: string;
  grammar_provider: string;
  /** Live checking also runs the local language model (Grammarly-style proofreading). */
  live_proofread?: boolean;
}

export interface AdminSettings extends Omit<PublicConfig, "languages" | "llm_configured" | "live_proofread"> {
  ai_api_endpoint: string;
  ai_local_server_url: string;
  ai_temperature: number;
  ai_max_context_chars: number;
  ai_max_output_tokens: number;
  ai_timeout_seconds: number;
  languagetool_url: string;
  libretranslate_url: string;
  prediction_source: "auto" | "ngram" | "llm";
  version_snapshot_minutes: number;
  max_versions_per_document: number;
  translation_languages: string[];
  has_api_key: boolean;
  updated_at: string;
  updated_by: string | null;
  ai_api_key?: string;
  clear_api_key?: boolean;
}

export interface AuditEntry {
  id: number;
  timestamp: string;
  username: string;
  action: string;
  action_label: string;
  object_type: string;
  object_id: string;
  description: string;
  ip_address: string | null;
  user_agent: string;
  metadata: Record<string, unknown>;
}

export interface SessionInfo {
  id: number;
  ip_address: string | null;
  user_agent: string;
  created_at: string;
  last_seen: string;
  current: boolean;
}

export interface DocComment {
  id: string;
  parent: string | null;
  author: UserRef | null;
  author_name: string;
  body: string;
  quote: string;
  edited: boolean;
  resolved: boolean;
  resolved_by: UserRef | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
  can_edit: boolean;
  can_delete: boolean;
}

export interface CommentThread extends DocComment {
  replies: DocComment[];
  can_resolve: boolean;
}

export interface DocTemplate {
  id: string;
  name: string;
  description: string;
  shared: boolean;
  source_filename: string;
  created_by_name: string;
  can_edit: boolean;
  created_at: string;
  updated_at: string;
}

export interface SpeechStatus {
  engine: "vosk" | "whisper" | "off" | string;
  available: boolean;
  /** true: words appear while speaking (Vosk); false: after each pause (Whisper). */
  streaming: boolean;
  language: string;
  model?: string;
  detail: string;
  https_port: string;
}
