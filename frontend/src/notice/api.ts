import { request } from "../lib/http";

/** 알림 키워드 한 개. interest = 온보딩 관심사, custom = 채팅으로 등록한 키워드 */
export type KeywordItem = {
  source: "interest" | "custom";
  id: number;
  keyword: string;
};
export type BoardScope = "school" | "faculty" | "dept";
export type BoardItem = { board_id: number; name: string; scope: BoardScope };

export const getKeywords = (signal: AbortSignal) =>
  request<{ items: KeywordItem[]; max_count: number }>("/api/me/keywords", {
    signal,
  });
export const deleteKeyword = (source: KeywordItem["source"], id: number) =>
  request<void>(`/api/me/keywords/${source}/${id}`, { method: "DELETE" });

export const listBoards = (signal: AbortSignal) =>
  request<{ items: BoardItem[] }>("/api/boards", { signal });
export const getMyBoards = (signal: AbortSignal) =>
  request<{ board_ids: number[]; is_default: boolean }>("/api/me/boards", {
    signal,
  });
export const saveMyBoards = (board_ids: number[], signal: AbortSignal) =>
  request<{ board_ids: number[] }>("/api/me/boards", {
    method: "PUT",
    body: JSON.stringify({ board_ids }),
    headers: { "Content-Type": "application/json" },
    signal,
  });
