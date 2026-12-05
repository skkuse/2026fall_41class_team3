import { useEffect } from "react";
import type { LatLng, MapMarker } from "./types";

type PlaceMarkerProps = {
  map: kakao.maps.Map;
  place: MapMarker;
  selected: boolean;
  onSelect: (placeId: string, position: LatLng) => void;
};

/** 카카오 지도 위 마커 하나. 화면(DOM)에는 아무것도 그리지 않는다. */
export default function PlaceMarker({
  map,
  place,
  selected,
  onSelect,
}: PlaceMarkerProps) {
  const { place_id: placeId, name, lat, lng } = place;

  useEffect(() => {
    const marker = new kakao.maps.Marker({
      map,
      position: new kakao.maps.LatLng(lat, lng),
      title: name,
      clickable: true,
      zIndex: selected ? 2 : 1,
    });
    const handleClick = () => onSelect(placeId, { lat, lng });
    kakao.maps.event.addListener(marker, "click", handleClick);
    return () => {
      kakao.maps.event.removeListener(marker, "click", handleClick);
      marker.setMap(null);
    };
  }, [map, placeId, name, lat, lng, selected, onSelect]);

  return null;
}
