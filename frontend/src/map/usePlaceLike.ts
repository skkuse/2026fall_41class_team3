import {
  useCallback,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from "react";
import {
  isUnauthorized,
  likeErrorMessage,
  likePlace,
  unlikePlace,
} from "./api";
import { applyLikeResult } from "./artifacts";
import type { MyLikes } from "./useMyLikes";
import type { LikeTarget, MapMarker } from "./types";

export type LikeFeedback = { kind: "error" | "done"; text: string };

type UsePlaceLikeOptions = {
  /** App(총괄)의 setMapMarkers. 응답에 맞춰 하트와 좋아요 수를 고친다. */
  onMarkersChange: Dispatch<SetStateAction<MapMarker[]>>;
  /** 401이면 부른다. 하트 상태는 그대로 둔다 (FR-MAP-11). */
  onUnauthorized: () => void;
  remember: MyLikes["remember"];
  forget: MyLikes["forget"];
};

function without<T>(record: Record<string, T>, key: string) {
  if (!(key in record)) return record;
  const next = { ...record };
  delete next[key];
  return next;
}

/**
 * 좋아요 등록·취소와 메모 저장. 하트 상태는 liked_by_me만 본다 (false면 PUT, true면 DELETE).
 * 좋아요 수는 검색 시점 값에 내 동작만 더한다: created/deleted가 true일 때만 ±1.
 * 실패하면 상태를 바꾸지 않고 그 장소에 안내 문구를 남긴다.
 */
export function usePlaceLike({
  onMarkersChange,
  onUnauthorized,
  remember,
  forget,
}: UsePlaceLikeOptions) {
  const [pending, setPending] = useState<Record<string, true>>({});
  const [feedback, setFeedback] = useState<Record<string, LikeFeedback>>({});
  // 상태 갱신 전에 다시 눌러도 요청이 두 번 가지 않게 바로 기록한다 (분당 30회 제한).
  const inFlight = useRef(new Set<string>());

  const run = useCallback(
    async (placeId: string, action: () => Promise<LikeFeedback | null>) => {
      if (inFlight.current.has(placeId)) return;
      inFlight.current.add(placeId);
      setPending((prev) => ({ ...prev, [placeId]: true }));
      setFeedback((prev) => without(prev, placeId));
      try {
        const done = await action();
        if (done) setFeedback((prev) => ({ ...prev, [placeId]: done }));
      } catch (error) {
        if (isUnauthorized(error)) onUnauthorized();
        else
          setFeedback((prev) => ({
            ...prev,
            [placeId]: { kind: "error", text: likeErrorMessage(error) },
          }));
      } finally {
        inFlight.current.delete(placeId);
        setPending((prev) => without(prev, placeId));
      }
    },
    [onUnauthorized],
  );

  const put = useCallback(
    (place: LikeTarget, memo: string, memoOnly: boolean) =>
      run(place.place_id, async () => {
        const result = await likePlace(place, memo);
        onMarkersChange((prev) =>
          applyLikeResult(prev, place.place_id, true, result.created ? 1 : 0),
        );
        remember(place.place_id, result.memo);
        if (!memoOnly) return null;
        return {
          kind: "done",
          text: result.memo ? "메모를 저장했어요." : "메모를 지웠어요.",
        };
      }),
    [run, onMarkersChange, remember],
  );

  /** 좋아요 등록. 메모를 함께 적었으면 같이 저장한다. */
  const like = useCallback(
    (place: LikeTarget, memo: string) => put(place, memo, false),
    [put],
  );

  /** 이미 좋아요한 장소의 메모만 바꾼다 (같은 PUT, 비우면 메모가 지워진다). */
  const saveMemo = useCallback(
    (place: LikeTarget, memo: string) => put(place, memo, true),
    [put],
  );

  const unlike = useCallback(
    (place: LikeTarget) =>
      run(place.place_id, async () => {
        const result = await unlikePlace(place.place_id);
        onMarkersChange((prev) =>
          applyLikeResult(prev, place.place_id, false, result.deleted ? -1 : 0),
        );
        forget(place.place_id);
        return null;
      }),
    [run, onMarkersChange, forget],
  );

  const clearFeedback = useCallback(
    (placeId: string) => setFeedback((prev) => without(prev, placeId)),
    [],
  );

  return {
    isPending: (placeId: string) => placeId in pending,
    feedbackOf: (placeId: string): LikeFeedback | undefined =>
      feedback[placeId],
    like,
    saveMemo,
    unlike,
    clearFeedback,
  };
}

export type PlaceLikes = ReturnType<typeof usePlaceLike>;
