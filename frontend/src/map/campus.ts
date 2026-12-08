import { useCallback, useState } from "react";
import data from "./campuses.json";
import type { CampusId, LatLng } from "./types";

// campuses.json은 backend/config/campuses.json의 사본이다. 한쪽을 고치면 다른 쪽도 함께 고친다.

export type Campus = {
  id: CampusId;
  name: string;
  center: LatLng;
  service_radius_m: number;
  default: boolean;
};

const campusIds: readonly CampusId[] = ["자연과학", "인문사회"];

export function isCampusId(value: unknown): value is CampusId {
  return campusIds.includes(value as CampusId);
}

export const CAMPUSES: Campus[] = data.campuses.flatMap((campus) =>
  isCampusId(campus.id) ? [{ ...campus, id: campus.id }] : [],
);

export const DEFAULT_CAMPUS_ID: CampusId = (
  CAMPUSES.find((campus) => campus.default) ?? CAMPUSES[0]
).id;

export function getCampus(id: CampusId): Campus {
  return CAMPUSES.find((campus) => campus.id === id) ?? CAMPUSES[0];
}

/** 브라우저에는 캠퍼스 id만 저장한다. 장소 데이터는 저장하지 않는다 (FR-MAP-13). */
const storageKey = "skkumate.campus";

function readStoredCampus(): CampusId {
  try {
    const stored = localStorage.getItem(storageKey);
    return isCampusId(stored) ? stored : DEFAULT_CAMPUS_ID;
  } catch {
    return DEFAULT_CAMPUS_ID;
  }
}

/** 첫 접속은 default 캠퍼스, 이후에는 마지막 선택을 쓴다. */
export function useCampus() {
  const [campus, setCampusState] = useState<CampusId>(readStoredCampus);

  const setCampus = useCallback((id: CampusId) => {
    setCampusState(id);
    try {
      localStorage.setItem(storageKey, id);
    } catch {
      /* 저장하지 못해도 이번 접속 동안은 선택이 유지된다. */
    }
  }, []);

  return [campus, setCampus] as const;
}
