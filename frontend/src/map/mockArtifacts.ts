// BE 없이 화면을 확인하는 mock 응답 (지도FE참고사항 7절 + 병합·모르는 type 시험용).
// 장소는 모두 자연과학캠퍼스 주변이고 place_url은 좋아요 PUT 규칙을 통과하는 형식이다.
import type { CampusId } from "./types";

const yuljeonCenter = {
  label: "자연과학캠퍼스 기준",
  lat: 37.294037,
  lng: 126.974516,
};

/** 지도FE참고사항 7절 정상 결과 (B는 전화 없음, C는 좋아요 수 조회 실패) */
const normal = {
  type: "map",
  center: yuljeonCenter,
  places: [
    {
      place_id: "1001",
      name: "예시 카페 A",
      address: "경기 수원시 장안구 서부로 2100",
      lat: 37.2948,
      lng: 126.9751,
      distance_m: 120,
      place_url: "http://place.map.kakao.com/1001",
      phone: "031-000-0001",
      category: "음식점 > 카페",
      like_count: 5,
      liked_by_me: true,
    },
    {
      place_id: "1002",
      name: "예시 식당 B",
      address: "경기 수원시 장안구 ...",
      lat: 37.2931,
      lng: 126.9731,
      distance_m: 240,
      place_url: "http://place.map.kakao.com/1002",
      phone: "",
      category: "음식점 > 한식",
      like_count: 0,
      liked_by_me: false,
    },
    {
      place_id: "1003",
      name: "예시 편의점 C",
      address: "경기 수원시 장안구 ...",
      lat: 37.2962,
      lng: 126.977,
      distance_m: 410,
      place_url: "http://place.map.kakao.com/1003",
      phone: "031-000-0003",
      category: "편의점",
      like_count: null,
      liked_by_me: false,
    },
  ],
};

/** 지도FE참고사항 7절 결과 없음 */
const empty = {
  type: "map",
  center: { label: "현재 지도 중심", lat: 37.294, lng: 126.9745 },
  places: [],
};

/** "김밥집이랑 편의점 둘 다" 같은 응답의 첫 artifact. 1003은 다음 artifact와 겹친다. */
const mergeFirst = {
  type: "map",
  center: yuljeonCenter,
  places: [
    {
      place_id: "2001",
      name: "예시 김밥 D",
      address: null,
      lat: 37.2952,
      lng: 126.9722,
      distance_m: 260,
      place_url: "http://place.map.kakao.com/2001",
      phone: "031-000-2001",
      category: "음식점 > 분식 > 김밥",
      like_count: 2,
      liked_by_me: false,
    },
    {
      place_id: "1003",
      name: "예시 편의점 C",
      address: "경기 수원시 장안구 ...",
      lat: 37.2962,
      lng: 126.977,
      distance_m: 410,
      place_url: "http://place.map.kakao.com/1003",
      phone: "031-000-0003",
      category: "편의점",
      like_count: null,
      liked_by_me: false,
    },
  ],
};

/** 두 번째 artifact. 1003이 다시 오며 뒤의 값(좋아요 수 1)이 이긴다. */
const mergeSecond = {
  type: "map",
  center: yuljeonCenter,
  places: [
    {
      place_id: "1003",
      name: "예시 편의점 C",
      address: "경기 수원시 장안구 ...",
      lat: 37.2962,
      lng: 126.977,
      distance_m: 410,
      place_url: "http://place.map.kakao.com/1003",
      phone: "031-000-0003",
      category: "편의점",
      like_count: 1,
      liked_by_me: false,
    },
    {
      place_id: "2002",
      name: "예시 편의점 E",
      address: "경기 수원시 장안구 서부로 2066",
      lat: 37.2923,
      lng: 126.9768,
      distance_m: 290,
      place_url: "http://place.map.kakao.com/2002",
      phone: null,
      category: null,
      like_count: 0,
      liked_by_me: false,
    },
  ],
};

export type MockPreset = {
  label: string;
  description: string;
  /** mock 장소가 있는 캠퍼스. 요청 캠퍼스처럼 장소에 붙는다. */
  campus: CampusId;
  /** 채팅 응답의 artifacts 배열과 같은 모양 */
  artifacts: unknown[];
};

export const mockPresets: MockPreset[] = [
  {
    label: "정상 3곳",
    description: "마커 3개 (A, B, C)",
    campus: "자연과학",
    artifacts: [normal],
  },
  {
    label: "빈 결과",
    description: "places: [] → 마커 모두 지움",
    campus: "자연과학",
    artifacts: [empty],
  },
  {
    label: "artifact 없음",
    description: "artifacts: [] → 마커 유지",
    campus: "자연과학",
    artifacts: [],
  },
  {
    label: "두 개 병합",
    description: "artifact 2개 → D, C, E (C는 하나만)",
    campus: "자연과학",
    artifacts: [mergeFirst, mergeSecond],
  },
  {
    label: "모르는 type",
    description: 'type: "calendar" → 무시, 마커 유지',
    campus: "자연과학",
    artifacts: [{ type: "calendar", events: [] }],
  },
];
