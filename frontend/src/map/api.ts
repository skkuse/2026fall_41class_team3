// 좋아요 API (backend/api/map_places.py). 모두 로그인이 필요하고 lib/http.ts의 request를 쓴다.
import { ApiError, request } from "../lib/http";
import type {
  LikeResult,
  LikeTarget,
  MyPlaceLike,
  UnlikeResult,
} from "./types";

const likePath = (placeId: string) =>
  `/api/places/${encodeURIComponent(placeId)}/like`;

/**
 * 좋아요 등록. 이미 좋아요한 장소면 메모만 바뀐다.
 * memo가 비면 보내지 않는다. 서버는 memo를 생략하면 기존 메모를 지우므로,
 * 메모를 지키려면 현재 메모를 다시 넘겨야 한다.
 */
export const likePlace = (place: LikeTarget, memo: string) => {
  const trimmed = memo.trim();
  return request<LikeResult>(likePath(place.place_id), {
    method: "PUT",
    body: JSON.stringify({
      place_url: place.place_url,
      campus: place.campus,
      ...(trimmed ? { memo: trimmed } : {}),
    }),
    headers: { "Content-Type": "application/json" },
  });
};

/** 좋아요 취소. 없던 좋아요여도 deleted:false로 정상 응답한다. */
export const unlikePlace = (placeId: string) =>
  request<UnlikeResult>(likePath(placeId), { method: "DELETE" });

/** 내 좋아요 전체 (최신순, 최대 100개). 캠퍼스 거르기는 화면에서 한다. */
export const listMyLikes = (signal: AbortSignal) =>
  request<{ items: MyPlaceLike[] }>("/api/me/place-likes", { signal });

export function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

/** 좋아요 요청 실패를 사용자에게 보일 문구로 바꾼다. */
export function likeErrorMessage(error: unknown): string {
  // request()는 네트워크 실패를 ApiError로 바꾸지 않는다 (계획 D6).
  if (!(error instanceof ApiError))
    return "서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.";
  switch (error.body.code) {
    case "LIKE_LIMIT_EXCEEDED":
      return "좋아요는 100개까지 저장할 수 있어요. 내 좋아요에서 정리한 뒤 다시 시도해 주세요.";
    case "RATE_LIMITED":
      // 좋아요 429에는 retry_after가 없다 (계획 D5).
      return "요청이 너무 많아요. 잠시 후 다시 시도해 주세요.";
    case "DB_ERROR":
      return "지금은 저장할 수 없어요. 잠시 후 다시 시도해 주세요.";
    case "INVALID_REQUEST":
      return error.body.message ?? "요청 형식이 올바르지 않습니다.";
    default:
      return error.message || "요청을 처리하지 못했습니다.";
  }
}
