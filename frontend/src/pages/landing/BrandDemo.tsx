import { useEffect, useId, useState } from "react";
import { useNavigate } from "react-router";
import type { Brand } from "../../features/brand/draft";
import { keepBrand, readBrand } from "../../features/brand/draft";
import { calm } from "../../features/brand/stage";
import { START, choiceOf, lookOf } from "../../features/brand/starter";
import { useInView } from "../../lib/useInView";
import { BrandStage } from "../start/BrandStage";

const SHOWN: Pick<Brand, "style" | "pack" | "sells">[] = [
  { style: "natural", pack: "takeaway", sells: "coffee" },
  { style: "retro", pack: "sandwich_box", sells: "sandwiches" },
  { style: "bold", pack: "bag", sells: "clothes" },
  { style: "cute", pack: "cup", sells: "coffee" },
  { style: "luxe", pack: "gift", sells: "jewelry" },
  { style: "calm", pack: "serum", sells: "care" },
];

/** Type a name and see it on real packaging; the rest happens on `/start`. */
export default function BrandDemo() {
  const id = useId();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [turn, setTurn] = useState(0);
  const [paused, setPaused] = useState(false);
  const [box, seen] = useInView<HTMLDivElement>();
  useEffect(() => {
    if (!seen || paused || calm()) return;
    const timer = setInterval(() => { setTurn((t) => t + 1); }, 4000);
    return () => { clearInterval(timer); };
  }, [seen, paused]);
  const shown = SHOWN[turn % SHOWN.length] ?? START;
  const brand: Brand = { ...START, ...shown, ...choiceOf(turn % 4, 0, { style: shown.style, first: turn % 10 }), first: turn % 10, pick: turn % 4, name };
  return (
    <div ref={box} className="relative size-full">
      <BrandStage look={lookOf({ ...brand, name: name.trim() || "وهج" })} pack={brand.pack} set={null} paused={paused} onPause={setPaused} className="size-full rounded-[1.5rem]">
        <form
          className="flex flex-col gap-2 p-4 sm:flex-row sm:p-5"
          onSubmit={(e) => {
            e.preventDefault();
            // An unfinished brand is not lost to a visit without a name.
            if (name.trim() || !readBrand()) keepBrand(brand);
            void navigate("/start");
          }}
        >
          <label htmlFor={id} className="sr-only">اسم مشروعك</label>
          <input
            id={id}
            type="text"
            maxLength={18}
            autoComplete="off"
            placeholder="اكتب اسم مشروعك"
            value={name}
            onChange={(e) => { setName(e.target.value); }}
            className="h-13 min-w-0 shrink-0 rounded-xl sm:flex-1 border-2 border-[#102544] bg-white px-4 text-title font-bold text-[#102544] placeholder:font-semibold placeholder:text-[#4e5e76]"
          />
          <button type="submit" className="h-13 shrink-0 rounded-xl bg-[#102544] px-6 text-label font-bold text-white transition-transform duration-300 ease-[cubic-bezier(.34,1.56,.64,1)] hover:scale-[1.03] active:scale-95">
            شكّل براندك
          </button>
        </form>
      </BrandStage>
    </div>
  );
}
