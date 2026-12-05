// 채팅 응답의 artifacts를 mapMarkers에 반영하는 순수 함수.
// FE 총괄도 import해서 쓴다. 타입 외의 import를 넣지 않는다 (Node로 바로 시험할 수 있게).
import type { CampusId, MapArtifact, MapMarker, MapPlace } from "./types";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** 서버는 빈 값을 null로 보내지만 ""도 없음으로 맞춘다. */
function optionalText(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

function toMapPlace(value: unknown): MapPlace | null {
  if (!isRecord(value)) return null;
  const { place_id, name, lat, lng, place_url } = value;
  if (
    typeof place_id !== "string" ||
    place_id === "" ||
    typeof name !== "string" ||
    !isFiniteNumber(lat) ||
    !isFiniteNumber(lng) ||
    typeof place_url !== "string"
  )
    return null;
  return {
    place_id,
    name,
    address: optionalText(value.address),
    lat,
    lng,
    distance_m: isFiniteNumber(value.distance_m) ? value.distance_m : null,
    place_url,
    phone: optionalText(value.phone),
    category: optionalText(value.category),
    like_count: isFiniteNumber(value.like_count) ? value.like_count : null,
    liked_by_me: value.liked_by_me === true,
  };
}

/**
 * map artifact로 읽을 수 있으면 정리한 값을, 아니면 null을 돌려준다.
 * 모르는 type은 null (무시). 장소가 있었는데 모두 형식이 틀리면 빈 결과로 오해하지 않게 null.
 */
export function toMapArtifact(value: unknown): MapArtifact | null {
  if (!isRecord(value) || value.type !== "map" || !Array.isArray(value.places))
    return null;
  const { center } = value;
  if (
    !isRecord(center) ||
    !isFiniteNumber(center.lat) ||
    !isFiniteNumber(center.lng)
  )
    return null;
  const places = value.places
    .map(toMapPlace)
    .filter((place): place is MapPlace => place !== null);
  if (value.places.length > 0 && places.length === 0) return null;
  return {
    type: "map",
    center: {
      label: typeof center.label === "string" ? center.label : "",
      lat: center.lat,
      lng: center.lng,
    },
    places,
  };
}

/**
 * 한 응답의 artifacts를 반영한 새 mapMarkers를 돌려준다.
 * - map artifact가 하나도 없으면 prev 그대로 (참조도 같음): 기존 마커 유지
 * - map artifact가 모두 비었으면 []: 마커 모두 지움 (FR-MAP-07)
 * - 그 밖에는 오는 순서대로 place_id로 병합해 교체. 같은 id는 처음 자리에 뒤의 값을 쓴다.
 *   응답과 응답 사이에는 교체한다 (계획 가정 A5). 누적하려면 merged를 prev로 채우고 시작하면 된다.
 * - 장소마다 그 artifact의 center를 search_center로 붙인다 (거리 기준점 표시용).
 * @param campus 그 요청에 쓴 캠퍼스. 좋아요 PUT에 쓰려고 장소마다 붙인다.
 */
export function applyMapArtifacts(
  prev: MapMarker[],
  artifacts: unknown,
  campus: CampusId,
): MapMarker[] {
  if (!Array.isArray(artifacts)) return prev;
  const maps = artifacts
    .map(toMapArtifact)
    .filter((artifact): artifact is MapArtifact => artifact !== null);
  if (maps.length === 0) return prev;

  const merged = new Map<string, MapMarker>();
  for (const artifact of maps)
    for (const place of artifact.places)
      merged.set(place.place_id, {
        ...place,
        campus,
        search_center: artifact.center,
      });
  return [...merged.values()];
}

/**
 * 좋아요 요청 결과를 반영한다. delta는 created/deleted가 true일 때만 ±1.
 * like_count가 null이면 그대로 null, 0 밑으로 내려가지 않는다.
 */
export function applyLikeResult(
  prev: MapMarker[],
  placeId: string,
  liked: boolean,
  delta: -1 | 0 | 1,
): MapMarker[] {
  if (!prev.some((marker) => marker.place_id === placeId)) return prev;
  return prev.map((marker) =>
    marker.place_id === placeId
      ? {
          ...marker,
          liked_by_me: liked,
          like_count:
            marker.like_count === null
              ? null
              : Math.max(0, marker.like_count + delta),
        }
      : marker,
  );
}
