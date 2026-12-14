/**
 * 连江沿海地名与海水养殖区（3D 沙盘标注数据）
 *
 * 坐标依据：
 *   - 黄岐镇：连江县政府黄岐镇简介“北纬 26°19′，东经 119°52′”
 *   - 苔菉镇：维基百科 26°21′27″N，119°55′55″E
 *   - 筱埕镇：维基百科 26°17′39″N，119°47′09″E
 *   - 下宫镇：连江县政府下宫镇简介“北纬 26°22′52.05″，东经 119°47′55.80″”
 *   - 安凯乡、马鼻镇：乡镇驻地近似点位（公开资料未给到秒级经纬度）
 *   - 村庄：按公开村情资料定位到对应岸段，均落在县界陆地内
 *   - 养殖区：按公开产业分布（定海湾深远海平台、黄岐湾网箱、安凯鲍鱼、
 *     官坞海带、苔菉渔排、下宫海带、马鼻滩涂缢蛏、奇达渔排）定位到对应海湾，
 *     海上点位均已避开县界陆地。
 *
 * 尺寸口径：165km 场景里真实米级养殖设施不足 1 像素，因此单体尺寸与区间距
 * 放大到百米级展示；相对方位、养殖类型与产业标签保持真实，不改变地理归属。
 */

/** 地名标签（村镇 + 主要养殖区） */
export const PLACE_LABELS = [
  // ---- 六个沿海乡镇 ----
  { id: 'town-mabi', kind: 'town', name: '马鼻镇', sub: '缢蛏 · 牡蛎', lng: 119.652, lat: 26.386 },
  { id: 'town-huangqi', kind: 'town', name: '黄岐镇', sub: '国家级中心渔港', lng: 119.8667, lat: 26.3167 },
  { id: 'town-tailu', kind: 'town', name: '苔菉镇', sub: '渔排 · 捕捞', lng: 119.9318, lat: 26.3576 },
  { id: 'town-xiaocheng', kind: 'town', name: '筱埕镇', sub: '海带 · 鲍鱼', lng: 119.7858, lat: 26.2942 },
  { id: 'town-ankai', kind: 'town', name: '安凯乡', sub: '鲍鱼 · 海带', lng: 119.822, lat: 26.338 },
  { id: 'town-xiagong', kind: 'town', name: '下宫镇', sub: '海带加工 · 可门港', lng: 119.79883, lat: 26.38113 },

  // ---- 有代表性的沿海村庄（俯视/拉近后显示，自由视角太远时自动隐藏）----
  { id: 'village-dinghai', kind: 'village', name: '定海村', sub: '定海古城', lng: 119.792, lat: 26.292, maxCamY: 60000, maxDist: 55000 },
  { id: 'village-guanwu', kind: 'village', name: '官坞村', sub: '海带之乡', lng: 119.807, lat: 26.284, maxCamY: 60000, maxDist: 55000 },
  { id: 'village-tongxin', kind: 'village', name: '同心村', sub: '鲍鱼养殖', lng: 119.828, lat: 26.318, maxCamY: 60000, maxDist: 55000 },
  { id: 'village-qida', kind: 'village', name: '奇达村', sub: '千年渔村', lng: 119.833, lat: 26.362, maxCamY: 60000, maxDist: 55000 },
  { id: 'village-beijiao', kind: 'village', name: '北茭村', sub: '天涯海角', lng: 119.955, lat: 26.37, maxCamY: 60000, maxDist: 55000 },

  // ---- 养殖区：major 标签在总览/俯视视图常显，其余俯视或拉近后显示 ----
  { id: 'zone-dinghai', kind: 'zone', name: '定海湾', sub: '深远海养殖平台群', lng: 119.79, lat: 26.26, major: true, maxDist: 300000 },
  { id: 'zone-huangqi', kind: 'zone', name: '黄岐湾', sub: '网箱养殖', lng: 119.885, lat: 26.275, major: true, maxDist: 300000 },
  { id: 'zone-mabi', kind: 'zone', name: '马鼻滩涂', sub: '缢蛏 · 牡蛎', lng: 119.715, lat: 26.418, major: true, maxDist: 300000 },
  { id: 'zone-xiagong', kind: 'zone', name: '可门湾', sub: '海带 · 网箱', lng: 119.85, lat: 26.43, major: true, maxDist: 300000 },
  { id: 'zone-ankai', kind: 'zone', name: '同心湾', sub: '鲍鱼养殖', lng: 119.848, lat: 26.308, maxCamY: 60000, maxDist: 55000 },
  { id: 'zone-guanwu', kind: 'zone', name: '官坞', sub: '海带养殖', lng: 119.825, lat: 26.288, maxCamY: 60000, maxDist: 55000 },
  { id: 'zone-tailu', kind: 'zone', name: '苔菉湾', sub: '海上渔排', lng: 119.97, lat: 26.34, maxCamY: 60000, maxDist: 55000 },
  { id: 'zone-qida', kind: 'zone', name: '奇达湾', sub: '鲍鱼 · 海带', lng: 119.878, lat: 26.405, maxCamY: 60000, maxDist: 55000 },
]

/**
 * 养殖区几何配置
 *
 * type:
 *   platforms —— 定海湾“百台万吨”深远海养殖平台（大型桁架平台 + 网箱）
 *   rafts     —— 传统木质渔排/网箱（矩形浮排 + 橘色浮筒）
 *   kelp      —— 海带养殖（长条形浮绠）
 *   tidal     —— 滩涂养殖（蛏埕/牡蛎架，低矮条带）
 *
 * 每个区用 rows/cols 排布；rotate 为该区行列相对正东方向的旋转（弧度），
 * 按各湾岸线走向手工给定，避免所有养殖区都“正南正北”像复制粘贴。
 */
export const AQUACULTURE_ZONES = [
  {
    id: 'dinghai-platforms',
    name: '定海湾深远海养殖平台群',
    type: 'platforms',
    lng: 119.79,
    lat: 26.26,
    rotate: 0.18,
    platformCount: 11, // 定海湾“百台万吨”已投放 11 台平台
    platformRows: 2,
    platformCols: 6,
    gapX: 1550,
    gapZ: 2100,
    platformLength: 760,
    platformWidth: 330,
    cageCount: 16,
    cageRadius: 190,
    cageSpreadX: 5600,
    cageSpreadZ: 3800,
  },
  {
    id: 'huangqi-rafts',
    name: '黄岐湾网箱养殖区',
    type: 'rafts',
    lng: 119.885,
    lat: 26.275,
    rotate: 0.04,
    rows: 10,
    cols: 16,
    gapX: 300,
    gapZ: 360,
    unitL: 160,
    unitW: 62,
    cageRatio: 0.22,
  },
  {
    id: 'ankai-rafts',
    name: '安凯同心鲍鱼养殖区',
    type: 'rafts',
    lng: 119.848,
    lat: 26.308,
    rotate: 0.12,
    rows: 8,
    cols: 12,
    gapX: 260,
    gapZ: 330,
    unitL: 140,
    unitW: 56,
    cageRatio: 0.12,
  },
  {
    id: 'guanwu-kelp',
    name: '官坞海带养殖区',
    type: 'kelp',
    lng: 119.825,
    lat: 26.288,
    rotate: 0.08,
    rows: 18,
    cols: 1,
    gapX: 0,
    gapZ: 96,
    unitL: 1600,
    unitW: 46,
  },
  {
    id: 'tailu-rafts',
    name: '苔菉海上渔排',
    type: 'rafts',
    lng: 119.97,
    lat: 26.34,
    rotate: 1.05,
    rows: 9,
    cols: 13,
    gapX: 270,
    gapZ: 340,
    unitL: 140,
    unitW: 54,
    cageRatio: 0.15,
  },
  {
    id: 'xiagong-kelp',
    name: '下宫可门湾养殖区',
    type: 'kelp',
    lng: 119.85,
    lat: 26.43,
    rotate: 0.3,
    rows: 14,
    cols: 1,
    gapX: 0,
    gapZ: 104,
    unitL: 1200,
    unitW: 42,
  },
  {
    id: 'mabi-tidal',
    name: '马鼻滩涂缢蛏养殖区',
    type: 'tidal',
    lng: 119.718,
    lat: 26.41,
    rotate: 0.62,
    rows: 10,
    cols: 9,
    gapX: 280,
    gapZ: 350,
    unitL: 560,
    unitW: 44,
  },
  {
    id: 'qida-rafts',
    name: '奇达渔排养殖区',
    type: 'rafts',
    lng: 119.878,
    lat: 26.405,
    rotate: -0.18,
    rows: 7,
    cols: 10,
    gapX: 280,
    gapZ: 340,
    unitL: 150,
    unitW: 58,
    cageRatio: 0.1,
  },
]