import { useEffect } from "react";
import type { SearchCenter } from "./types";

type SearchCenterMarkerProps = {
  map: kakao.maps.Map;
  center: SearchCenter;
};

/**
 * 지금 보이는 검색 결과의 거리 기준점 (artifact의 center). 장소 말풍선의 "기준점으로부터 ○m"가 이 지점에서 잰 거리다.
 * 지도 가운데 +(다음 검색의 기준)와 헷갈리지 않게 동그란 점과 "기준점" 글자로 그린다 (표현은 사용자 결정 12-05).
 * 화면(DOM)에는 아무것도 그리지 않고 카카오 CustomOverlay로 지도 위에 올린다.
 */
export default function SearchCenterMarker({
  map,
  center,
}: SearchCenterMarkerProps) {
  const { lat, lng, label } = center;

  useEffect(() => {
    // 점 크기만큼의 요소를 가운데 기준(0.5, 0.5)으로 놓고, 글자는 그 아래에 붙인다.
    const dot = document.createElement("div");
    dot.className =
      "pointer-events-none relative size-3 rounded-full border-2 border-solid border-white bg-[#d9480f] shadow-[0_1px_4px_rgba(0,0,0,0.35)]";
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", `거리 기준점: ${label}`);
    const text = document.createElement("span");
    text.className =
      "absolute top-full left-1/2 mt-1 -translate-x-1/2 rounded-full bg-white/95 px-1.5 py-px text-[11px] font-semibold whitespace-nowrap text-[#d9480f] shadow-[0_1px_3px_rgba(0,0,0,0.2)]";
    text.textContent = "기준점";
    dot.append(text);

    const overlay = new kakao.maps.CustomOverlay({
      map,
      position: new kakao.maps.LatLng(lat, lng),
      content: dot,
      xAnchor: 0.5,
      yAnchor: 0.5,
      zIndex: 0,
    });
    return () => overlay.setMap(null);
  }, [map, lat, lng, label]);

  return null;
}
