import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../lib/http";
import { isUnauthorized, listMyLikes } from "./api";
import type { MyPlaceLike } from "./types";

type Status = "idle" | "loading" | "ready" | "error";

type State = {
  /** 이 목록의 주인. 로그인 사용자가 바뀌면 이전 값은 쓰지 않는다. */
  owner: number | null;
  status: Status;
  items: MyPlaceLike[];
  error: string;
  /** 이 화면에서 한 좋아요 동작으로 알게 된 메모. 목록보다 우선한다. */
  known: Record<string, string | null>;
  /** 불러온 뒤 좋아요를 취소한 장소. 내 좋아요 창에서 다시 켤 수 있게 목록에는 남긴다. */
  cancelled: Record<string, true>;
};

const emptyState = (owner: number | null): State => ({
  owner,
  status: "idle",
  items: [],
  error: "",
  known: {},
  cancelled: {},
});

function listErrorMessage(error: unknown): string {
  if (!(error instanceof ApiError))
    return "서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.";
  return "내 좋아요 목록을 불러오지 못했어요. 잠시 후 다시 시도해 주세요.";
}

/**
 * 내 좋아요 목록. 메모는 artifact에 없고 이 목록에만 있어서 (계획 D3)
 * 장소 말풍선의 메모와 "내 좋아요" 창이 같이 쓴다. 메모리에만 둔다 (FR-MAP-13).
 */
export function useMyLikes(userId: number | null, onUnauthorized: () => void) {
  const [stored, setStored] = useState<State>(() => emptyState(userId));
  const controllerRef = useRef<AbortController | null>(null);
  const state = stored.owner === userId ? stored : emptyState(userId);

  const update = useCallback(
    (change: (prev: State) => State) =>
      setStored((prev) =>
        change(prev.owner === userId ? prev : emptyState(userId)),
      ),
    [userId],
  );

  /** 서버에서 다시 불러온다. 비로그인이면 아무것도 하지 않는다. */
  const load = useCallback(() => {
    if (userId === null) return;
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    update((prev) => ({ ...prev, status: "loading", error: "" }));
    listMyLikes(controller.signal)
      .then(({ items }) => {
        if (controller.signal.aborted) return;
        update((prev) => ({ ...prev, status: "ready", items, cancelled: {} }));
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (isUnauthorized(error)) {
          update((prev) => ({ ...prev, status: "idle" }));
          onUnauthorized();
          return;
        }
        update((prev) => ({
          ...prev,
          status: "error",
          error: listErrorMessage(error),
        }));
      });
  }, [userId, update, onUnauthorized]);

  /** 아직 한 번도 불러오지 않았을 때만 불러온다 (말풍선에서 메모가 필요할 때). */
  const ensureLoaded = useCallback(() => {
    if (state.status === "idle") load();
  }, [state.status, load]);

  /** 좋아요 등록·메모 저장 응답의 메모를 기억한다. */
  const remember = useCallback(
    (placeId: string, memo: string | null) =>
      update((prev) => {
        const cancelled = { ...prev.cancelled };
        delete cancelled[placeId];
        return {
          ...prev,
          known: { ...prev.known, [placeId]: memo },
          cancelled,
        };
      }),
    [update],
  );

  /** 좋아요를 취소한 장소를 표시한다. 다음에 불러올 때 목록에서 빠진다. */
  const forget = useCallback(
    (placeId: string) =>
      update((prev) => ({
        ...prev,
        known: { ...prev.known, [placeId]: null },
        cancelled: { ...prev.cancelled, [placeId]: true },
      })),
    [update],
  );

  /** 그 장소의 메모. undefined면 아직 모른다 (그동안 메모 저장을 막는다, 계획 D9). */
  const memoOf = (placeId: string): string | null | undefined => {
    if (placeId in state.known) return state.known[placeId];
    if (state.status !== "ready") return undefined;
    return state.items.find((item) => item.place_id === placeId)?.memo ?? null;
  };

  const isCancelled = (placeId: string) => placeId in state.cancelled;

  // 사용자가 바뀌거나 화면이 사라지면 진행 중인 요청을 버린다.
  useEffect(() => () => controllerRef.current?.abort(), [userId]);

  return {
    loggedIn: userId !== null,
    status: state.status,
    items: state.items,
    /** 지금 좋아요 중인 장소 수 (취소한 장소 제외). */
    likedCount: state.items.filter(
      (item) => !(item.place_id in state.cancelled),
    ).length,
    error: state.error,
    load,
    ensureLoaded,
    remember,
    forget,
    memoOf,
    isCancelled,
  };
}

export type MyLikes = ReturnType<typeof useMyLikes>;
