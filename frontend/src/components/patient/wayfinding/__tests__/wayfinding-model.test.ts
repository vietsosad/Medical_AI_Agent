import { describe, expect, it } from "vitest";

import { journeyStations } from "@/lib/care-journey";

import { FLOOR_PROGRESS, bandLayout, corridorCenter, floorPercent, standingStage, stationLeft } from "../wayfinding-model";

describe("vạch dẫn đường: dải trạm", () => {
  it("đặt bốn trạm ở tâm bốn cột đều nhau", () => {
    expect([1, 2, 3, 4].map((stage) => stationLeft(stage as 1 | 2 | 3 | 4))).toEqual([12.5, 37.5, 62.5, 87.5]);
  });

  it("người bệnh đứng ở trạm hiện tại, hoặc trạm cuối khi cả bốn trạm đã xong", () => {
    expect(standingStage(journeyStations(2))).toBe(2);
    expect(standingStage(journeyStations(4, {}, true))).toBe(4);
  });

  it("trạm 3: vạch tô tới trạm 3, hình người bước từ trạm 2, đốm sáng mời sang trạm 4", () => {
    const layout = bandLayout(journeyStations(3));
    expect(layout.at).toBe(3);
    expect(layout.fill).toBe(50);
    expect(layout.fillFrom).toBe(25);
    expect(layout.walker).toBe(62.5);
    expect(layout.walkerFrom).toBe(37.5);
    expect(layout.beckon).toEqual({ from: 62.5, to: 87.5 });
    expect(layout.nodes.map((node) => node.look)).toEqual(["done", "done", "current", "upcoming"]);
    // Ba dấu chân cho mỗi chặng đã đi; chặng vừa đi in theo nhịp bước.
    expect(layout.prints).toHaveLength(6);
    expect(layout.prints.at(-1)?.delay).toBeGreaterThan(layout.prints[0].delay);
  });

  it("đi hết bốn trạm: không còn đốm sáng mời đi tiếp", () => {
    const layout = bandLayout(journeyStations(4, {}, true));
    expect(layout.complete).toBe(true);
    expect(layout.fill).toBe(75);
    expect(layout.beckon).toBeNull();
  });

  it("lối cấp cứu: trạm cuối thành Cấp cứu, các trạm ở giữa bị bỏ qua, vạch nối thẳng tới đó", () => {
    const layout = bandLayout(journeyStations(2), true);
    expect(layout.at).toBe(2);
    expect(layout.fill).toBe(75);
    expect(layout.walkerFrom).toBe(layout.walker);
    expect(layout.nodes.map((node) => node.look)).toEqual(["done", "current", "skipped", "alert"]);
    expect(layout.beckon).toEqual({ from: 37.5, to: 87.5 });
  });

  it("rẽ cấp cứu khi đã ở quầy kết quả thì người bệnh lùi về trạm 3", () => {
    const layout = bandLayout(journeyStations(4, {}, true), true);
    expect(layout.at).toBe(3);
    expect(layout.nodes.at(-1)?.look).toBe("alert");
  });
});

describe("vạch dẫn đường: sơ đồ tầng và hành lang", () => {
  it("quãng đường tới các trạm tăng dần từ cửa vào tới quầy kết quả", () => {
    const steps = [FLOOR_PROGRESS[0], FLOOR_PROGRESS[1], FLOOR_PROGRESS[2], FLOOR_PROGRESS[3], FLOOR_PROGRESS[4]];
    expect(steps).toEqual([...steps].sort((a, b) => a - b));
    expect(steps.at(-1)).toBe(100);
  });

  it("đổi toạ độ sơ đồ ra phần trăm để đặt chữ lên SVG", () => {
    expect(floorPercent(171, "x")).toBe("50.00%");
    expect(floorPercent(352, "y")).toBe("100.00%");
  });

  it("tâm cột của lưới bốn phòng tính cả ba khe 24px", () => {
    expect(corridorCenter(0)).toBe("calc((100% - 72px) * 1 / 8 + 0px)");
    expect(corridorCenter(3)).toBe("calc((100% - 72px) * 7 / 8 + 72px)");
  });
});
