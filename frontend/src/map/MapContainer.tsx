import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type Ref,
} from "react";
import LoadingIndicator from "../components/LoadingIndicator";
import { Button } from "../components/ui/button";
import { getCampus } from "./campus";
import DistanceLine from "./DistanceLine";
import { loadKakaoMaps } from "./kakaoLoader";
import PlaceInfoModal from "./PlaceInfoModal";
import PlaceList from "./PlaceList";
import PlaceMarker from "./PlaceMarker";
import SearchCenterMarker from "./SearchCenterMarker";
import type { CampusId, LatLng, MapMarker, SearchCenter } from "./types";
import type { MyLikes } from "./useMyLikes";
import type { PlaceLikes } from "./usePlaceLike";

/** 부모(MapChatView)가 전송 시점의 지도 중심을 읽을 때 쓴다. */
export type MapHandle = {
  /** 지도가 아직 없으면 undefined (그때는 location을 보내지 않는다). */
  getCenter(): LatLng | undefined;
};

type MapContainerProps = {
  ref?: Ref<MapHandle>;
  visible: boolean;
  campus: CampusId;
  markers: MapMarker[];
  placeToOpen?: { id: string };
  /** 오른쪽 채팅 패널이 열려 있으면 "결과 전체 보기" 때 그만큼 비운다. */
  chatOpen: boolean;
  like: PlaceLikes;
  myLikes: MyLikes;
};

/** 1km 원이 화면에 들어오는 정도. 화면을 보며 조정한다 (가정 A14). */
const initialLevel = 5;

const circleStyle = {
  strokeWeight: 2,
  strokeColor: "#236b55",
  strokeOpacity: 0.85,
  strokeStyle: "solid",
  fillColor: "#236b55",
  fillOpacity: 0.07,
};

function keepCenterRelayout(map: kakao.maps.Map) {
  const center = map.getCenter();
  map.relayout();
  map.setCenter(center);
}

export default function MapContainer({
  ref,
  visible,
  campus,
  markers,
  placeToOpen,
  chatOpen,
  like,
  myLikes,
}: MapContainerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const openedPlaceRequest = useRef<typeof placeToOpen>(undefined);
  const circleRef = useRef<kakao.maps.Circle | null>(null);
  const campusRef = useRef(campus);
  const [map, setMap] = useState<kakao.maps.Map | null>(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  // 디자인의 selectedPlace는 id로 들고 객체는 markers에서 꺼낸다.
  // 그래야 좋아요 뒤에도 최신 값이 보이고, 새 결과에 그 장소가 없으면 말풍선이 닫힌다.
  const [selectedId, setSelectedId] = useState<string | null>(null);

  // 다른 캠퍼스에서 검색한 장소는 숨기고 개수만 알린다 (계획 가정 A6).
  const visibleMarkers = useMemo(
    () => markers.filter((marker) => marker.campus === campus),
    [markers, campus],
  );
  const hiddenCount = markers.length - visibleMarkers.length;
  // 지금 보이는 결과의 거리 기준점. 한 응답이면 보통 하나다 (같은 좌표는 하나로).
  const searchCenters = useMemo(() => {
    const unique = new Map<string, SearchCenter>();
    for (const { search_center: center } of visibleMarkers)
      unique.set(`${center.lat},${center.lng}`, center);
    return [...unique.values()];
  }, [visibleMarkers]);
  const selectedPlace =
    visibleMarkers.find((marker) => marker.place_id === selectedId) ?? null;

  const closeInfo = useCallback(() => setSelectedId(null), []);

  // 마커나 목록에서 고르면 그 장소로 지도를 옮기고 말풍선을 연다.
  // 화면 가장자리의 마커를 눌러도 말풍선이 잘리지 않게 한다 (사용자 확인 12-05).
  // 좌표를 받아서 쓰므로 markers가 바뀌어도 함수가 그대로라 마커를 다시 만들지 않는다.
  const selectPlace = useCallback(
    (placeId: string, position: LatLng) => {
      setSelectedId(placeId);
      map?.panTo(new kakao.maps.LatLng(position.lat, position.lng));
    },
    [map],
  );
  const selectFromList = useCallback(
    (placeId: string) => {
      const place = visibleMarkers.find(
        (marker) => marker.place_id === placeId,
      );
      if (place) selectPlace(placeId, place);
    },
    [visibleMarkers, selectPlace],
  );

  // 새 결과가 와도 지도를 자동으로 옮기지 않는다 (가정 A7). 대신 이 버튼으로 모두 보이게 한다.
  const showAll = useCallback(() => {
    const container = containerRef.current;
    if (!map || !container || visibleMarkers.length === 0) return;
    // 마커만 보는 것이 목적이라 열린 말풍선은 닫는다 (화면 위쪽에서 말풍선이 잘리지 않게).
    // 확대 수준은 제한하지 않는다: 붙어 있는 장소는 1단계까지 확대해야 구분된다 (사용자 확인 12-04).
    setSelectedId(null);
    const bounds = new kakao.maps.LatLngBounds();
    for (const marker of visibleMarkers)
      bounds.extend(new kakao.maps.LatLng(marker.lat, marker.lng));
    // 거리를 어디서 쟀는지 함께 보이게 기준점도 넣는다.
    for (const center of searchCenters)
      bounds.extend(new kakao.maps.LatLng(center.lat, center.lng));
    const width = container.clientWidth;
    const narrow = width <= 600;
    const top = narrow ? 80 : 100;
    const right = chatOpen && width > 960 ? 410 : 50;
    const bottom = narrow ? Math.round(container.clientHeight * 0.4) + 30 : 50;
    const left = narrow ? 40 : 340;
    map.setBounds(bounds, top, right, bottom, left);
  }, [map, visibleMarkers, searchCenters, chatOpen]);

  // 지도를 만들기 전에 캠퍼스가 바뀌면 그 값을 기억했다가 생성할 때 쓴다.
  useEffect(() => {
    campusRef.current = campus;
  }, [campus]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    let cancelled = false;
    let circle: kakao.maps.Circle | null = null;

    loadKakaoMaps()
      .then((maps) => {
        if (cancelled) return;
        const selected = getCampus(campusRef.current);
        const center = new maps.LatLng(
          selected.center.lat,
          selected.center.lng,
        );
        const created = new maps.Map(container, {
          center,
          level: initialLevel,
        });
        circle = new maps.Circle({
          ...circleStyle,
          map: created,
          center,
          radius: selected.service_radius_m,
        });
        circleRef.current = circle;
        setLoadError("");
        setMap(created);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setLoadError(
          error instanceof Error
            ? error.message
            : "지도를 불러오지 못했습니다.",
        );
      });

    return () => {
      cancelled = true;
      circle?.setMap(null);
      circleRef.current = null;
      container.replaceChildren();
      setMap(null);
    };
  }, [attempt]);

  // 캠퍼스 토글: 중심과 원을 함께 옮긴다.
  useEffect(() => {
    if (!map) return;
    const selected = getCampus(campus);
    const center = new kakao.maps.LatLng(
      selected.center.lat,
      selected.center.lng,
    );
    map.setCenter(center);
    circleRef.current?.setPosition(center);
    circleRef.current?.setRadius(selected.service_radius_m);
  }, [map, campus]);

  // 숨겨졌던 탭이 다시 보이면 크기를 다시 계산한다.
  useEffect(() => {
    if (map && visible) keepCenterRelayout(map);
  }, [map, visible]);

  useEffect(() => {
    if (!map || !visible || !placeToOpen || openedPlaceRequest.current === placeToOpen) return;
    const place = visibleMarkers.find(({ place_id }) => place_id === placeToOpen.id);
    if (!place) return;

    const frame = requestAnimationFrame(() => {
      openedPlaceRequest.current = placeToOpen;
      selectPlace(place.place_id, place);
    });
    return () => {
      cancelAnimationFrame(frame);
    };
  }, [map, visible, placeToOpen, visibleMarkers, selectPlace]);

  // 사이드바 접기, 창 크기 변화에도 빈칸이 생기지 않게 한다.
  useEffect(() => {
    const container = containerRef.current;
    if (!map || !container) return;
    const observer = new ResizeObserver(() => {
      if (container.clientWidth > 0 && container.clientHeight > 0)
        keepCenterRelayout(map);
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, [map]);

  // 지도 빈 곳을 누르면 말풍선을 닫는다.
  useEffect(() => {
    if (!map) return;
    kakao.maps.event.addListener(map, "click", closeInfo);
    return () => kakao.maps.event.removeListener(map, "click", closeInfo);
  }, [map, closeInfo]);

  useImperativeHandle(
    ref,
    () => ({
      getCenter() {
        if (!map) return undefined;
        const center = map.getCenter();
        return { lat: center.getLat(), lng: center.getLng() };
      },
    }),
    [map],
  );

  return (
    <div className="absolute inset-0 bg-[#eef1ef]">
      {/* isolate: 카카오 내부 z-index가 목록·말풍선 바깥 요소 위로 올라오지 않게 한다. */}
      <div ref={containerRef} className="isolate size-full" />
      {map &&
        searchCenters.map((center) => (
          <SearchCenterMarker
            key={`${center.lat},${center.lng}`}
            map={map}
            center={center}
          />
        ))}
      {map &&
        visibleMarkers.map((marker) => (
          <PlaceMarker
            key={marker.place_id}
            map={map}
            place={marker}
            selected={marker.place_id === selectedId}
            onSelect={selectPlace}
          />
        ))}
      {/* 검색 기준이 되는 지도 가운데 (FR-MAP-02). 원 안팎 판정은 서버가 하므로 표시만 한다.
          말풍선이 열려 있으면 그 장소가 가운데로 오므로 마커를 가리지 않게 숨긴다. */}
      {map && !selectedPlace && (
        // 선 하나(불투명)로 그려 가로·세로가 겹치는 곳이 진해지지 않게 한다. 흰 테두리는 어두운 지도에서도 보이게.
        <svg
          className="pointer-events-none absolute top-1/2 left-1/2 -translate-1/2"
          width="14"
          height="14"
          viewBox="0 0 14 14"
          aria-hidden="true"
        >
          <path d="M7 0V14M0 7H14" stroke="#ffffff" strokeWidth="3.5" />
          <path d="M7 0V14M0 7H14" stroke="#24332d" strokeWidth="1.5" />
        </svg>
      )}
      {map && selectedPlace && (
        <DistanceLine
          map={map}
          from={selectedPlace.search_center}
          to={selectedPlace}
        />
      )}
      {map && selectedPlace && (
        <PlaceInfoModal
          key={selectedPlace.place_id}
          map={map}
          place={selectedPlace}
          like={like}
          myLikes={myLikes}
          onClose={closeInfo}
        />
      )}
      {map && (
        <PlaceList
          places={visibleMarkers}
          selectedId={selectedPlace?.place_id ?? null}
          onSelect={selectFromList}
          onShowAll={showAll}
          hiddenCount={hiddenCount}
        />
      )}
      {!map && !loadError && (
        <LoadingIndicator label="지도를 불러오는 중" className="pointer-events-none absolute inset-0" />
      )}
      {loadError && (
        <div
          className="absolute top-1/2 left-1/2 grid w-[min(420px,calc(100%-2rem))] -translate-1/2 gap-3 rounded-md border border-solid border-calendar-border bg-white px-4 py-3.5 text-[0.84rem] text-[#252525] shadow-[0_6px_20px_rgba(22,56,44,0.12)]"
          role="alert"
        >
          <p className="m-0">{loadError}</p>
          <Button
            type="button"
            size="sm"
            className="cursor-pointer justify-self-start"
            onClick={() => {
              setLoadError("");
              setAttempt((count) => count + 1);
            }}
          >
            다시 시도
          </Button>
        </div>
      )}
    </div>
  );
}
