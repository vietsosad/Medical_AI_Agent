import type { ReactNode } from "react";

import { JOURNEY_ROOMS, roomNumber, type JourneyStage } from "@/lib/care-journey";
import { cn } from "@/lib/utils";

/**
 * Biển số phòng: ô vuông màu thương hiệu in "Phòng 01".."Phòng 04", như biển
 * treo trước cửa phòng khám. Chỉ để nhìn; tên phòng đọc được nằm ở dòng chữ
 * bên cạnh (RoomPlaque) nên ô này ẩn khỏi trình đọc màn hình.
 */
export function RoomPlate({ stage, className }: { stage: JourneyStage; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "flex size-14 shrink-0 flex-col items-center justify-center rounded-2xl bg-brand text-brand-foreground shadow-[inset_0_-3px_0_rgba(0,0,0,0.18)]",
        className,
      )}
    >
      {/* Đặt line-height trên từng dòng: --tw-leading không kế thừa từ thẻ cha. */}
      <span className="text-sm font-semibold leading-4">Phòng</span>
      <span className="mt-0.5 text-2xl font-extrabold leading-7">{roomNumber(stage)}</span>
    </span>
  );
}

interface RoomPlaqueProps {
  stage: JourneyStage;
  /** Tiêu đề vốn có của màn, đặt nguyên vẹn: biển phòng chỉ thêm tên phòng phía trên. */
  children: ReactNode;
  className?: string;
}

/**
 * Biển phòng của một trạm: số phòng, tên phòng viết hoa, rồi tiêu đề của màn.
 * Biển trượt xuống nhẹ khi vào phòng. Tên phòng nằm ngoài thẻ tiêu đề để tên
 * đọc được của tiêu đề giữ nguyên.
 */
export function RoomPlaque({ stage, children, className }: RoomPlaqueProps) {
  return (
    <div className={cn("wf-sign-in flex items-center gap-4", className)} style={{ animationDelay: "150ms" }}>
      <RoomPlate stage={stage} />
      <div className="min-w-0">
        <p className="text-sm font-bold uppercase leading-5 tracking-[0.06em] text-brand">{JOURNEY_ROOMS[stage].room}</p>
        {children}
      </div>
    </div>
  );
}
