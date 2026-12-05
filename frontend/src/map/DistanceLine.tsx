import { useEffect } from "react";
import type { LatLng } from "./types";

type DistanceLineProps = {
  map: kakao.maps.Map;
  from: LatLng;
  to: LatLng;
};

/**
 * 고른 장소와 거리 기준점을 잇는 점선. 말풍선의 "기준점으로부터 ○m"가 어디서 잰 거리인지 보여 준다 (사용자 결정 12-05).
 * 화면(DOM)에는 아무것도 그리지 않는다.
 */
export default function DistanceLine({ map, from, to }: DistanceLineProps) {
  const { lat: fromLat, lng: fromLng } = from;
  const { lat: toLat, lng: toLng } = to;

  useEffect(() => {
    const line = new kakao.maps.Polyline({
      map,
      path: [
        new kakao.maps.LatLng(fromLat, fromLng),
        new kakao.maps.LatLng(toLat, toLng),
      ],
      strokeWeight: 2,
      strokeColor: "#d9480f",
      strokeOpacity: 0.8,
      strokeStyle: "shortdash",
    });
    return () => line.setMap(null);
  }, [map, fromLat, fromLng, toLat, toLng]);

  return null;
}
