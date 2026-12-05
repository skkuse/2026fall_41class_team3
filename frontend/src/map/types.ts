export type CampusId = "자연과학" | "인문사회";

export type LatLng = { lat: number; lng: number };

/** 채팅 응답의 map artifact에 담긴 장소 하나 (backend/tools/places.py) */
export type MapPlace = {
  place_id: string;
  name: string;
  /** 서버는 빈 값을 null로 보낸다. ""도 없음으로 취급한다. */
  address: string | null;
  lat: number;
  lng: number;
  distance_m: number | null;
  place_url: string;
  phone: string | null;
  category: string | null;
  /** null이면 좋아요 수 조회에 실패한 것이므로 숨긴다. */
  like_count: number | null;
  liked_by_me: boolean;
};

/** 서버가 정한 검색 기준 위치. distance_m은 이 지점에서 잰 거리다. */
export type SearchCenter = LatLng & {
  /** "현재 지도 중심" 또는 "자연과학캠퍼스 기준" 같은 이름 */
  label: string;
};

export type MapArtifact = {
  type: "map";
  center: SearchCenter;
  places: MapPlace[];
};

/**
 * 지도에 그리는 장소. artifact에 없는 값 두 개를 붙인다.
 * - campus: 검색한 시점의 캠퍼스 (좋아요 PUT에 필요)
 * - search_center: 그 장소가 들어 있던 artifact의 center (거리 기준점을 지도에 그리려고)
 * 기준점을 App에 따로 두지 않고 장소마다 붙인 이유: App 상태는 mapMarkers 하나로 두기로 한
 * 안내 문서(총괄FE참고사항)에 맞추려는 것. 한 응답의 장소는 기준점이 같다 (사용자 결정 12-05).
 */
export type MapMarker = MapPlace & {
  campus: CampusId;
  search_center: SearchCenter;
};

/** 좋아요 요청에 필요한 값. 지도 마커와 내 좋아요 항목 모두 가지고 있다. */
export type LikeTarget = Pick<MapMarker, "place_id" | "place_url" | "campus">;

export type LikeResult = {
  place_id: string;
  created: boolean;
  memo: string | null;
};

export type UnlikeResult = { place_id: string; deleted: boolean };

export type MyPlaceLike = {
  place_id: string;
  place_url: string;
  memo: string | null;
  campus: CampusId;
};
