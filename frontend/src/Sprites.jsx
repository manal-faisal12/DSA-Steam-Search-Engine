// Original pixel-art sprites, drawn as grids of coloured squares (no image files, nothing copied).
const PALETTE = {
  g: "#8cff3f", d: "#4bbf1c", h: "#d8ffb0", k: "#060a0f",
  v: "#b18cff", w: "#d9e8ff", o: "#ffb03a", c: "#bff0ff",
  b: "#b9772f", u: "#4a5a80", y: "#ffc857", n: "#6b3f12", p: "#ff6bd6",
};

const SPRITES = {
  slime: [
    "....gggg....", "..gggggggg..", ".gghhgggggg.", ".ghhgggggggg", "gggggggggggg",
    "gggkkgggkkgg", "gggkkgggkkgg", "gggggkkggggg", "dggggggggggd", ".dddddddddd.",
  ],
  rocket: [
    ".....vv.....", "....vvvv....", "...vvccvv...", "...vvccvv...", "...vvvvvv...", "...vvvvvv...",
    "..vvvvvvvv..", ".vvv.vv.vvv.", ".vv..vv..vv.", ".....oo.....", ".....oo.....", "......o.....",
  ],
  chest: [
    ".bbbbbbbbbb.", "bddddddddddb", "bbbbbbbbbbbb", "yyyyyyyyyyyy",
    "bbbbbyybbbbb", "bbbbbyybbbbb", "bbbbbbbbbbbb", "nnnnnnnnnnnn",
  ],
  ship: [
    "......g.......", ".....ggg......", "....gwwwg.....", "...ggwcwgg....", "..gggwwwggg...", ".ggggggggggg..",
    "gg.gg.g.gg.gg.", "g..oo...oo..g.", ".....ooo......",
  ],
  alien: [
    "..v......v..", "...v....v...", "..vvvvvvvv..", ".vvwvvvvwvv.", "vvvvvvvvvvvv", "v.vvvvvvvv.v", "v.v......v.v", "...vv..vv...",
  ],
  console: [
    "uuuuuuuuuuuu", "ukkkkkkkkkku", "ukggggggggku", "ukgddddddgku", "ukggggggggku", "ukkkkkkkkkku",
    "uwwuuuuuyouu", "uwuwuuuuuoyu", "uwwuuuuuuuuu", "uuuuuuuuuuuu",
  ],
  pad: [
    "..uuuuuuuu..", ".uuwuuuuyuu.", "uuwwwuuuyouu", "uuuwuuuuuouu", "uuuuuuuuuuuu", "uuuuu..uuuuu", ".uuu....uuu.",
  ],
  stick: [
    "....pp....", "....pp....", ".....u....", ".....u....", "uuuuuuuuuu", "uwuuuuuyou", "uuuuuuuuuu",
  ],
  potion: [
    "....bbbb....", ".....ww.....", ".....ww.....", "....wwww....", "...wwppww...",
    "..wwppppww..", "..wppppppw..", "..wppppppw..", "..wwppppww..", "...wwwwww...",
  ],
};

export default function PixelArt({ sprite, className = "" }) {
  const rows = SPRITES[sprite];
  const cells = [];
  rows.forEach((row, y) => {
    [...row].forEach((ch, x) => {
      if (ch !== ".") cells.push(<rect key={`${x}-${y}`} x={x} y={y} width="1.02" height="1.02" fill={PALETTE[ch]} />);
    });
  });
  return (
    <svg className={`pixel ${className}`} viewBox={`0 0 ${Math.max(...rows.map((r) => r.length))} ${rows.length}`} shapeRendering="crispEdges" aria-hidden="true">
      {cells}
    </svg>
  );
}
