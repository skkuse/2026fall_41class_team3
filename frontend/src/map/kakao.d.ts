// 카카오 지도 JavaScript SDK 가운데 이 앱이 쓰는 부분만 선언한다.
// https://apis.map.kakao.com/web/documentation/

export {};

declare global {
  namespace kakao.maps {
    function load(callback: () => void): void;

    class LatLng {
      constructor(lat: number, lng: number);
      getLat(): number;
      getLng(): number;
    }

    class LatLngBounds {
      constructor();
      extend(latlng: LatLng): void;
      isEmpty(): boolean;
    }

    type MapOptions = { center: LatLng; level?: number };

    class Map {
      constructor(container: HTMLElement, options: MapOptions);
      setCenter(latlng: LatLng): void;
      getCenter(): LatLng;
      panTo(latlng: LatLng): void;
      relayout(): void;
      setBounds(
        bounds: LatLngBounds,
        paddingTop?: number,
        paddingRight?: number,
        paddingBottom?: number,
        paddingLeft?: number,
      ): void;
      setLevel(level: number): void;
      getLevel(): number;
      getProjection(): MapProjection;
    }

    /** 지도 좌표 ↔ 지도 영역 안의 화면 좌표(px) 변환 */
    class MapProjection {
      containerPointFromCoords(latlng: LatLng): Point;
    }

    class Point {
      x: number;
      y: number;
    }

    type PolylineOptions = {
      map?: Map;
      path: LatLng[];
      strokeWeight?: number;
      strokeColor?: string;
      strokeOpacity?: number;
      strokeStyle?: string;
      zIndex?: number;
    };

    class Polyline {
      constructor(options: PolylineOptions);
      setMap(map: Map | null): void;
    }

    type CircleOptions = {
      map?: Map;
      center: LatLng;
      radius: number;
      strokeWeight?: number;
      strokeColor?: string;
      strokeOpacity?: number;
      strokeStyle?: string;
      fillColor?: string;
      fillOpacity?: number;
      zIndex?: number;
    };

    class Circle {
      constructor(options: CircleOptions);
      setMap(map: Map | null): void;
      setPosition(latlng: LatLng): void;
      setRadius(radius: number): void;
    }

    type MarkerOptions = {
      map?: Map;
      position: LatLng;
      title?: string;
      clickable?: boolean;
      zIndex?: number;
    };

    class Marker {
      constructor(options: MarkerOptions);
      setMap(map: Map | null): void;
      setPosition(latlng: LatLng): void;
      setTitle(title: string): void;
      setZIndex(zIndex: number): void;
    }

    type CustomOverlayOptions = {
      map?: Map;
      position: LatLng;
      content: HTMLElement | string;
      xAnchor?: number;
      yAnchor?: number;
      zIndex?: number;
      clickable?: boolean;
    };

    class CustomOverlay {
      constructor(options: CustomOverlayOptions);
      setMap(map: Map | null): void;
      setPosition(latlng: LatLng): void;
      setZIndex(zIndex: number): void;
    }

    namespace event {
      function addListener(
        target: object,
        type: string,
        handler: (...args: unknown[]) => void,
      ): void;
      function removeListener(
        target: object,
        type: string,
        handler: (...args: unknown[]) => void,
      ): void;
    }
  }

  interface Window {
    kakao?: { maps: typeof kakao.maps };
  }
}
