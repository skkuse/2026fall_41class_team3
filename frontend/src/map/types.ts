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

export type MapArtifact = {
  type: "map";
  center: LatLng & { label: string };
  places: MapPlace[];
};

/** 지도에 그리는 장소. 좋아요 PUT에 쓰려고 검색한 시점의 캠퍼스를 붙인다. */
export type MapMarker = MapPlace & { campus: CampusId };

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
