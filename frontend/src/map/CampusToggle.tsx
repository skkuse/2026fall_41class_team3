import { Button } from "../components/ui/button";
import { CAMPUSES } from "./campus";
import type { CampusId } from "./types";

type CampusToggleProps = {
  value: CampusId;
  onChange: (campus: CampusId) => void;
};

export default function CampusToggle({ value, onChange }: CampusToggleProps) {
  return (
    <div
      className="inline-flex gap-0.5 rounded-lg bg-secondary p-0.5"
      role="group"
      aria-label="캠퍼스 선택"
    >
      {CAMPUSES.map((campus) => (
        <Button
          key={campus.id}
          type="button"
          size="sm"
          variant={campus.id === value ? "default" : "ghost"}
          className="cursor-pointer"
          aria-pressed={campus.id === value}
          title={campus.name}
          onClick={() => onChange(campus.id)}
        >
          {campus.id}
        </Button>
      ))}
    </div>
  );
}
