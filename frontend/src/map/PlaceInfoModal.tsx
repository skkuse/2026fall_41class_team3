import { ExternalLink, Heart, MapPin, Phone, X } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "../components/ui/button";
import { formatDistance, hasText, isKakaoPlaceUrl } from "./format";
import type { MapMarker } from "./types";

type PlaceInfoModalProps = {
  map: kakao.maps.Map;
  place: MapMarker;
  onClose: () => void;
};

/**
 * 장소 정보. 화면을 막는 모달이 아니라 마커 위 말풍선이다 (FR-MAP-06, 디자인 4.4.3).
 * 카카오 CustomOverlay 안에 React portal로 그린다. 문자열은 모두 React 텍스트로만 그린다.
 */
export default function PlaceInfoModal({
  map,
  place,
  onClose,
}: PlaceInfoModalProps) {
  const [container] = useState(() => document.createElement("div"));
  const { lat, lng } = place;

  useEffect(() => {
    const overlay = new kakao.maps.CustomOverlay({
      content: container,
      position: new kakao.maps.LatLng(lat, lng),
      yAnchor: 1,
      zIndex: 10,
      clickable: true,
    });
    overlay.setMap(map);
    return () => overlay.setMap(null);
  }, [map, container, lat, lng]);

  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [onClose]);

  const distance = formatDistance(place.distance_m);

  return createPortal(
    // 아래 여백은 마커 그림 위로 말풍선을 띄우는 자리다.
    <div className="pointer-events-none pb-[46px]">
      <article
        className="pointer-events-auto relative w-[min(280px,calc(100vw-2rem))] cursor-default rounded-xl bg-white p-3.5 text-left text-[13px] text-[#24332d] shadow-[0_6px_24px_rgba(22,56,44,0.22)]"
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
              <dd className="m-0">기준 위치에서 {distance}</dd>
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

        <div className="mt-3 flex items-center gap-2">
          {/* 2단계: 모양만. 3단계에서 좋아요 API와 연결한다. */}
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="cursor-not-allowed"
            aria-pressed={place.liked_by_me}
            disabled
            title="좋아요는 다음 단계에서 연결합니다"
          >
            <Heart
              className={
                place.liked_by_me
                  ? "fill-destructive text-destructive"
                  : "text-muted-foreground"
              }
              aria-hidden="true"
            />
            {place.liked_by_me ? "좋아요 취소" : "좋아요"}
          </Button>
          {place.like_count !== null && (
            <span className="text-[12px] text-muted-foreground">
              좋아요 {place.like_count}
            </span>
          )}
        </div>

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
          className="absolute -bottom-1.5 left-1/2 size-3 -translate-x-1/2 rotate-45 bg-white"
          aria-hidden="true"
        />
      </article>
    </div>,
    container,
  );
}
