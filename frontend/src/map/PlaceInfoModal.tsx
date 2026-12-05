import { ExternalLink, Heart, MapPin, Phone, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "../components/ui/button";
import { cn } from "../lib/utils";
import { formatDistance, hasText, isKakaoPlaceUrl } from "./format";
import type { MapMarker } from "./types";
import type { MyLikes } from "./useMyLikes";
import type { LikeFeedback, PlaceLikes } from "./usePlaceLike";

type PlaceInfoModalProps = {
  map: kakao.maps.Map;
  place: MapMarker;
  like: PlaceLikes;
  myLikes: MyLikes;
  onClose: () => void;
};

const MEMO_MAX = 30;
/** 말풍선을 마커 위에 띄울 때 마커 그림만큼 비우는 높이(px). 아래 wrapper의 pb와 같다. */
const ABOVE_GAP = 46;

type Point = { x: number; y: number };

/**
 * 말풍선을 마커 위에 띄우면 거리 기준점(점과 그 아래 "기준점" 글자)을 덮는지.
 * 덮으면 말풍선을 마커 아래에 띄운다 (사용자 결정 12-05). 좌표는 지도 영역 안의 px.
 */
function coversSearchCenter(
  marker: Point,
  center: Point,
  width: number,
  height: number,
) {
  const left = marker.x - width / 2;
  const right = marker.x + width / 2;
  const top = marker.y - ABOVE_GAP - height;
  const bottom = marker.y - ABOVE_GAP + 8; // 꼬리
  return (
    center.x - 24 < right &&
    center.x + 24 > left &&
    center.y - 8 < bottom &&
    center.y + 28 > top
  );
}

/**
 * 장소 정보. 화면을 막는 모달이 아니라 마커 위 말풍선이다 (FR-MAP-06, 디자인 4.4.3).
 * 카카오 CustomOverlay 안에 React portal로 그린다. 문자열은 모두 React 텍스트로만 그린다.
 */
export default function PlaceInfoModal({
  map,
  place,
  like,
  myLikes,
  onClose,
}: PlaceInfoModalProps) {
  const [container] = useState(() => document.createElement("div"));
  const cardRef = useRef<HTMLElement>(null);
  const [placement, setPlacement] = useState<"above" | "below">("above");
  const { lat, lng, place_id: placeId } = place;
  const { lat: centerLat, lng: centerLng } = place.search_center;
  const memo = myLikes.memoOf(placeId);
  const pending = like.isPending(placeId);
  const feedback = like.feedbackOf(placeId);
  const { ensureLoaded } = myLikes;
  const { clearFeedback } = like;

  // 좋아요한 장소의 메모는 내 좋아요 목록에만 있다. 처음 필요할 때 불러온다 (계획 D3).
  const needsMemo = place.liked_by_me && memo === undefined;
  useEffect(() => {
    if (needsMemo) ensureLoaded();
  }, [needsMemo, ensureLoaded]);

  // 말풍선을 닫으면 지난 안내 문구는 지운다.
  useEffect(() => () => clearFeedback(placeId), [clearFeedback, placeId]);

  useEffect(() => {
    const overlay = new kakao.maps.CustomOverlay({
      content: container,
      position: new kakao.maps.LatLng(lat, lng),
      yAnchor: placement === "above" ? 1 : 0,
      zIndex: 10,
      clickable: true,
    });
    overlay.setMap(map);
    return () => overlay.setMap(null);
  }, [map, container, lat, lng, placement]);

  // 말풍선이 기준점을 가리지 않게 위·아래를 고른다. 말풍선 크기가 바뀌거나(메모 불러옴, 안내 문구)
  // 확대 수준이 바뀌면 다시 계산한다. 지도를 끌어 옮기는 것은 둘의 상대 위치를 바꾸지 않는다.
  useEffect(() => {
    const card = cardRef.current;
    if (!card) return;
    const update = () => {
      if (card.offsetHeight === 0) return; // 아직 지도에 붙지 않음
      const projection = map.getProjection();
      const marker = projection.containerPointFromCoords(
        new kakao.maps.LatLng(lat, lng),
      );
      const center = projection.containerPointFromCoords(
        new kakao.maps.LatLng(centerLat, centerLng),
      );
      setPlacement(
        coversSearchCenter(marker, center, card.offsetWidth, card.offsetHeight)
          ? "below"
          : "above",
      );
    };
    const observer = new ResizeObserver(update);
    observer.observe(card);
    kakao.maps.event.addListener(map, "zoom_changed", update);
    return () => {
      observer.disconnect();
      kakao.maps.event.removeListener(map, "zoom_changed", update);
    };
  }, [map, lat, lng, centerLat, centerLng]);

  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [onClose]);

  const distance = formatDistance(place.distance_m);

  return createPortal(
    // 위에 띄울 때 아래 여백은 마커 그림 자리다 (ABOVE_GAP). 아래에 띄울 때는 마커 끝에서 조금만 띄운다.
    <div
      className={
        placement === "above"
          ? "pointer-events-none pb-[46px]"
          : "pointer-events-none pt-2"
      }
    >
      <article
        ref={cardRef}
        // 카카오 오버레이 칸의 white-space를 물려받지 않게 줄 바꿈을 다시 켠다 (긴 안내 문구가 카드 밖으로 나가던 문제).
        className="pointer-events-auto relative w-[min(280px,calc(100vw-2rem))] cursor-default rounded-xl bg-white p-3.5 text-left text-[13px] wrap-break-word break-keep whitespace-normal text-[#24332d] shadow-[0_6px_24px_rgba(22,56,44,0.22)]"
        role="dialog"
        aria-label={place.name}
      >
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <h3 className="m-0 text-[15px] leading-snug font-semibold break-keep">
              {place.name}
            </h3>
            {hasText(place.category) && (
              <p className="m-0 mt-0.5 text-[12px] text-muted-foreground">
                {place.category}
              </p>
            )}
          </div>
          <Button
            type="button"
            size="icon-xs"
            variant="ghost"
            className="-mt-0.5 -mr-1 cursor-pointer"
            aria-label="장소 정보 닫기"
            onClick={onClose}
          >
            <X aria-hidden="true" />
          </Button>
        </div>

        <dl className="m-0 mt-2.5 grid gap-1.5">
          {hasText(place.address) && (
            <div className="flex gap-1.5">
              <dt className="shrink-0 pt-px">
                <MapPin
                  className="size-3.5 text-muted-foreground"
                  aria-label="주소"
                />
              </dt>
              <dd className="m-0 break-keep">{place.address}</dd>
            </div>
          )}
          {distance && (
            <div className="flex gap-1.5">
              <dt className="shrink-0 text-muted-foreground">거리</dt>
              <dd className="m-0">기준점으로부터 {distance}</dd>
            </div>
          )}
          {hasText(place.phone) && (
            <div className="flex gap-1.5">
              <dt className="shrink-0 pt-px">
                <Phone
                  className="size-3.5 text-muted-foreground"
                  aria-label="전화"
                />
              </dt>
              <dd className="m-0">
                <a
                  className="text-primary no-underline hover:underline"
                  href={`tel:${place.phone.replace(/[^\d+]/g, "")}`}
                >
                  {place.phone}
                </a>
              </dd>
            </div>
          )}
        </dl>

        <LikeSection
          // 좋아요 상태나 메모가 바뀌면 입력칸을 그 값으로 다시 채운다.
          key={`${place.liked_by_me}:${memo === undefined ? "?" : (memo ?? "")}`}
          place={place}
          memo={memo}
          memoStatus={myLikes.status}
          loggedIn={myLikes.loggedIn}
          pending={pending}
          feedback={feedback}
          onLike={(draft) => void like.like(place, draft)}
          onUnlike={() => void like.unlike(place)}
          onSaveMemo={(draft) => void like.saveMemo(place, draft)}
          onRetryMemo={myLikes.load}
        />

        {isKakaoPlaceUrl(place.place_url) && (
          <a
            className="mt-3 inline-flex items-center gap-1 text-[12.5px] text-primary no-underline hover:underline"
            href={place.place_url}
            target="_blank"
            rel="noopener noreferrer"
          >
            카카오맵에서 보기
            <ExternalLink className="size-3.5" aria-hidden="true" />
          </a>
        )}

        <span
          className={cn(
            "absolute left-1/2 size-3 -translate-x-1/2 rotate-45 bg-white",
            placement === "above" ? "-bottom-1.5" : "-top-1.5",
          )}
          aria-hidden="true"
        />
      </article>
    </div>,
    container,
  );
}

type LikeSectionProps = {
  place: MapMarker;
  /** undefined면 아직 모른다. 그동안 메모 저장을 막는다 (계획 D9). */
  memo: string | null | undefined;
  memoStatus: MyLikes["status"];
  loggedIn: boolean;
  pending: boolean;
  feedback: LikeFeedback | undefined;
  onLike: (memo: string) => void;
  onUnlike: () => void;
  onSaveMemo: (memo: string) => void;
  onRetryMemo: () => void;
};

/**
 * 하트 버튼, 좋아요 수, 메모.
 * 좋아요 전에는 적은 메모를 좋아요와 함께 저장하고, 좋아요 뒤에는 메모만 고칠 수 있다.
 */
function LikeSection({
  place,
  memo,
  memoStatus,
  loggedIn,
  pending,
  feedback,
  onLike,
  onUnlike,
  onSaveMemo,
  onRetryMemo,
}: LikeSectionProps) {
  const inputId = useId();
  const liked = place.liked_by_me;
  const memoKnown = memo !== undefined;
  const [draft, setDraft] = useState(memo ?? "");
  const trimmed = draft.trim();
  const memoChanged = trimmed !== (memo ?? "");
  // 한글 조합 중에는 maxLength가 잠시 적용되지 않아 31자가 될 수 있다. 그 상태로는 보내지 않는다 (서버는 422).
  const tooLong = trimmed.length > MEMO_MAX;

  let memoHint = "";
  if (!liked) memoHint = "좋아요할 때 함께 저장돼요.";
  else if (!memoKnown && !loggedIn)
    memoHint = "로그인하면 메모를 볼 수 있어요.";
  else if (!memoKnown && memoStatus === "error")
    memoHint = "메모를 불러오지 못했어요.";
  else if (!memoKnown) memoHint = "메모를 불러오는 중이에요.";

  return (
    <form
      className="mt-3 grid gap-2 border-0 border-t border-solid border-border pt-3"
      aria-busy={pending}
      onSubmit={(event) => {
        event.preventDefault();
        if (pending || tooLong) return;
        if (!liked) onLike(draft);
        else if (memoKnown && memoChanged) onSaveMemo(draft);
      }}
    >
      <div className="flex items-center gap-2">
        {/* 좋아요 전에는 제출 버튼이라 메모 칸에서 Enter를 눌러도 좋아요가 된다. */}
        <Button
          type={liked ? "button" : "submit"}
          size="sm"
          variant="outline"
          className="cursor-pointer"
          aria-pressed={liked}
          disabled={pending}
          onClick={liked ? onUnlike : undefined}
        >
          <Heart
            className={
              liked
                ? "fill-destructive text-destructive"
                : "text-muted-foreground"
            }
            aria-hidden="true"
          />
          {liked ? "좋아요 취소" : "좋아요"}
        </Button>
        {place.like_count !== null && (
          <span className="text-[12px] text-muted-foreground">
            좋아요 {place.like_count}
          </span>
        )}
        {pending && (
          <span className="text-[12px] text-muted-foreground" role="status">
            처리 중…
          </span>
        )}
      </div>

      <div className="grid gap-1">
        <label
          htmlFor={inputId}
          className="flex justify-between text-[12px] text-muted-foreground"
        >
          <span>{liked ? "메모" : "메모 (선택)"}</span>
          <span
            className={tooLong ? "text-destructive" : undefined}
            aria-hidden="true"
          >
            {trimmed.length}/{MEMO_MAX}
          </span>
        </label>
        <div className="flex gap-1.5">
          <input
            id={inputId}
            value={draft}
            maxLength={MEMO_MAX}
            disabled={pending || (liked && !memoKnown)}
            // 안내문은 저장되지 않는다 (FR-MAP-13). 이름을 직접 적도록 유도
            placeholder={liked ? "메모 없음" : place.name}
            className="h-8 min-w-0 flex-1 rounded-md border border-solid border-input bg-white px-2.5 text-[13px] text-[#24332d] outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:bg-secondary disabled:text-muted-foreground"
            onChange={(event) => setDraft(event.target.value)}
          />
          {liked && (
            <Button
              type="submit"
              size="sm"
              className="cursor-pointer"
              disabled={pending || !memoKnown || !memoChanged}
            >
              저장
            </Button>
          )}
        </div>
        {memoHint && (
          <p className="m-0 flex items-center gap-1 text-[12px] text-muted-foreground">
            {memoHint}
            {liked && !memoKnown && memoStatus === "error" && (
              <Button
                type="button"
                size="xs"
                variant="link"
                className="h-auto cursor-pointer p-0 text-[12px]"
                onClick={onRetryMemo}
              >
                다시 불러오기
              </Button>
            )}
          </p>
        )}
      </div>

      {feedback && (
        <p
          className={`m-0 text-[12px] ${feedback.kind === "error" ? "text-destructive" : "text-primary"}`}
          role={feedback.kind === "error" ? "alert" : "status"}
        >
          {feedback.text}
        </p>
      )}
    </form>
  );
}
