import { ApiError, request } from "../lib/http";
import { toMapArtifact } from "../map/artifacts";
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
  request<{ items: SavedConversation[] }>("/api/chat/conversations", {
    signal,
  });

export const getChatMessages = (id: string, signal: AbortSignal) =>
  request<{ items: SavedMessage[] }>(
    `/api/chat/conversations/${encodeURIComponent(id)}/messages`,
    { signal },
  );

export const deleteChatConversation = (id: string) =>
  request<void>(`/api/chat/conversations/${encodeURIComponent(id)}`, {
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

export function describeArtifacts(artifacts: unknown): string {
  const maps = Array.isArray(artifacts)
    ? artifacts.map(toMapArtifact).filter((artifact) => artifact !== null)
    : [];
  if (maps.length === 0) return "지도 artifact 없음 → 마커 유지";
  const places = maps.reduce(
    (sum, artifact) => sum + artifact.places.length,
    0,
  );
  if (places === 0) return "빈 결과 → 마커 모두 지움";
  const labels = [...new Set(maps.map((artifact) => artifact.center.label))];
  return `지도 artifact ${maps.length}개, 장소 ${places}곳 (${labels.join(", ")})`;
}
