import { ApiError, request } from "../lib/http";
import type { CampusId, LatLng } from "../map/types";

export const MAX_MESSAGE_LEN = 2000;
const TIMEOUT_MS = 65_000;

export type ChatRequest = {
  message: string;
  campus: CampusId;
  location?: LatLng;
  conversation_id?: string;
};

export type ChatResponse = {
  conversation_id: string;
  reply: string;
  artifacts: unknown;
};

type SavedConversation = { id: string; title: string | null };

type SavedMessage = {
  id: number;
  role: "user" | "agent";
  content: string;
  created_at: string;
};

export const getChatConversations = (signal: AbortSignal) =>
  request<{ items: SavedConversation[] }>("/api/conversations", {
    signal,
  });

export const getChatMessages = (id: string, signal: AbortSignal) =>
  request<{ messages: SavedMessage[] }>(
    `/api/conversations/${encodeURIComponent(id)}/messages`,
    { signal },
  );

export const deleteChatConversation = (id: string) =>
  request<void>(`/api/conversations/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });

export const postChat = (body: ChatRequest) =>
  request<ChatResponse>("/api/chat", {
    method: "POST",
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json" },
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });

export function isConversationNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

export function chatErrorMessage(error: unknown): string {
  if (error instanceof DOMException && error.name === "TimeoutError")
    return "응답이 65초 안에 오지 않았어요. 잠시 후 다시 시도해 주세요.";
  if (!(error instanceof ApiError))
    return "서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.";
  if (error.status === 404)
    return "대화를 찾지 못해 새 대화로 바꿨어요. 다시 보내 주세요.";
  return `${error.message} (${error.status} ${error.body.code ?? ""})`.trim();
}

export const renameChatConversation = (id: string, title: string) =>
  request<{ id: string; title: string }>(
    `/api/conversations/${encodeURIComponent(id)}`,
    {
      method: "PATCH",
      body: JSON.stringify({ title }),
      headers: { "Content-Type": "application/json" },
    },
  );