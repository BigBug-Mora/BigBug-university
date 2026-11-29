export type Proposal = {
  id: string;
  base_revision_id: string;
  status: "pending" | "applying" | "confirmed" | "rejected" | "stale";
  applied_revision_id: string | null;
  changes: {
    field: string;
    value: string | number | boolean;
    unit: string | null;
    approximate: boolean;
    source: "seller";
    per_area_unit: string | null;
  }[];
};

export type ChatMessage = {
  turn_id: string;
  sequence_no: number;
  kind: "user_text" | "agent_reply";
  turn_status: "pending" | "running" | "completed" | "failed";
  body: string;
  client_action_id: string | null;
  proposal: Proposal | null;
  answer_proposal_id?: string | null;
};

export type History = {
  conversation_id: string;
  messages: ChatMessage[];
  next_before: number | null;
};
