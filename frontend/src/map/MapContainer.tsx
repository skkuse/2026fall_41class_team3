import {
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type Ref,
} from "react";
import { Button } from "../components/ui/button";
import { getCampus } from "./campus";
import { loadKakaoMaps } from "./kakaoLoader";
import type { CampusId, LatLng } from "./types";

/** 부모(MapChatView)가 전송 시점의 지도 중심을 읽을 때 쓴다. */
export type MapHandle = {
  /** 지도가 아직 없으면 undefined (그때는 location을 보내지 않는다). */
  getCenter(): LatLng | undefined;
};

type MapContainerProps = {
  ref?: Ref<MapHandle>;
  visible: boolean;
  campus: CampusId;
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
}: MapContainerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const circleRef = useRef<kakao.maps.Circle | null>(null);
  const campusRef = useRef(campus);
  const [map, setMap] = useState<kakao.maps.Map | null>(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);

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
      <div ref={containerRef} className="size-full" />
      {!map && !loadError && (
        <p
          className="absolute top-1/2 left-1/2 m-0 -translate-1/2 rounded-md border border-solid border-calendar-border bg-white px-3 py-2.5 text-[0.84rem] text-[#252525]"
          role="status"
        >
          지도를 불러오는 중입니다.
        </p>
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
