export type Step = { kind: string; label: string; start?: string; end?: string; category?: string };

export type MatchSummary = {
  match_id: string;
  notice_id: string;
  title: string;
  housing_type: string;
  notice_status: string;
  eligibility_status: "ELIGIBLE" | "NEEDS_REVIEW" | "INELIGIBLE";
  decision_state: string;
  fulfillment_score: number;
  effective_deadline: string | null;
  badges: string[];
  cancelled_at: string | null;
  schedule_timeline: { steps: Step[] };
  can_undismiss?: boolean;
};

export type RuleItem = {
  field: string | null;
  label: string;
  op: string | null;
  target: unknown;
  value: unknown;
  result: "PASS" | "FAIL" | "REVIEW";
  reason?: string;
  note?: string;
  is_estimated: boolean;
};

export type CategoryResult = {
  code: string;
  name: string;
  deadline: string | null;
  status: string;
  items: RuleItem[];
  pass_count: number;
  total_count: number;
  priority_badges: string[];
};

export type Evaluation = {
  status: string;
  categories: CategoryResult[];
  eligible_categories: string[];
  representative: string | null;
  fulfillment_score: number;
  effective_deadline: string | null;
  derived: Record<string, unknown>;
  rules_source?: "API" | "MANUAL";
};

export type Poi = {
  category: string;
  name: string;
  lat: number;
  lng: number;
  walking_minutes: number | null;
  distance_meters: number | null;
  is_promoted_highlight: boolean;
};

export type Detail = {
  match: MatchSummary & {
    viewed_notice_version: number | null;
    decision_notice_version: number | null;
    eligible_categories: string[];
  };
  notice: {
    notice_id: string;
    status: string;
    source_type: string;
    source_url: string | null;
    current_version: number;
    shown_version: number;
    is_corrected: boolean;
    last_synced_at: string;
    title: string;
    housing_type: string;
    announcement_date: string;
    price_summary: { items: { area: string; min: number; max: number }[]; unit: string };
    total_units: number;
    address: string;
    lat: number;
    lng: number;
    schedule_timeline: { steps: Step[] };
    has_unparsed_conditions: boolean;
    application_deadline: string;
  };
  pois: Poi[];
  evaluation: Evaluation | null;
  rules_override: null | { updated_at: string; note: string | null };
  evaluation_history: { evaluated_at: string; trigger: string; notice_version: number; status: string; score: number }[];
  changes_since_viewed: Record<string, { label: string; before: unknown; after: unknown }>;
  read_only: boolean;
  disclaimer: string;
};

export type Profile = Record<string, any>;
