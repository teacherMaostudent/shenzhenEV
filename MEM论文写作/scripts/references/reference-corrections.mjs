// Verified against Zotero attachment fulltext on 2026-11-16.
// Keep citation keys stable. Apply after every Zotero export so corrections survive sync.
const article = (author, journal, year, volume, number, pages, doi) => ({type:'article',fields:{author,journal,year,volume,number,pages,...(doi?{doi}: {})}});
const thesis = (author, school, year, address) => ({type:'mastersthesis',fields:{author,school,year,address}});
export const corrections = {
  auto3KLAUYLP: article('陈银光 and 于守健','智能计算机与应用','2018','8','6','54--57'),
  autoR6HQZ3V3: {type:'article',fields:{year:'2019',number:'18',pages:'58--59',doi:'10.19699/j.cnki.issn2096-0298.2019.18.058'}},
  autoM7HHFAFU: article('董田田 and 董学士 and 张睿 and 崔居福','青岛大学学报(自然科学版)','2020','33','4','50--54'),
  autoMS65ULNV: article('陈磊 and 任若恩','系统管理学报','2009','18','3','241--248'),
  autoXJPYT3S2: article('陈磊 and 任若恩','系统管理学报','2009','18','3','241--248'),
  auto2ZTK6282: article('叶宝林 and 戴本岙 and 张鸣剑 and 高慧敏 and 吴维敏','南京信息工程大学学报(自然科学版)','2024','16','3','291--310','10.13878/j.cnki.jnuist.20230905002'),
  autoT3QLCBZV: article('刘博 and 王明烁 and 李永 and 陈洪丽 and 李建强','北京工业大学学报','2021','47','8','925--941','10.11936/bjutxb2020120037'),
  autoH5F7MGVX: article('孙水发 and 李小龙 and 李伟生 and 雷大江 and 李思慧 and 杨柳 and 吴义熔','计算机科学与探索','2023','17','1','27--52','10.3778/j.issn.1673-9418.2207060'),
  autoUG5QZX34: article('刘杰 and 尚学群 and 宋凌云 and 谭亚聪','软件学报','2022','33','10','3582--3618','10.13328/j.cnki.jos.006626'),
  auto3NCUUB2I: article('王健宗 and 孔令炜 and 黄章成 and 肖京','计算机工程','2021','47','4','1--12'),
  autoPGAWX2V8: article('邱慧聪','科技和产业','2024','24','23','193--197'),
  auto5R8ITRAM: article('严干贵 and 刘华南 and 韩凝晖 and 陈宋宋 and 于东民','中国电机工程学报','2021','41','18','6271--6283','10.13334/j.0258-8013.pcsee.202001'),
  auto7HHPXVLH: article('沈燕 and 卢恺 and 尹浩东 and 孙会君','交通运输工程与信息学报','2025','23','3','5--18','10.19961/j.cnki.1672-4747.2025.04.003'),
  autoH77ZPV33: article('孙华丽 and 李泽平 and 马腾','系统工程理论与实践','2023','43','9','2701--2713','10.12011/SETP2022-2617'),
  autoI2MUBBFY: article('刘康琳 and 张泽宇 and 蒋婧雯 and 宫洵 and 陈垚','吉林大学学报(工学版)','2026','56','2','464--472'),
  autoVFRFVMWC: article('许晓君 and 张梓茵','物流科技','2025','48','22','27--31'),
  autoF8C7AEWL: article('陈前虎 and 邹澄昊 and 黄初冬 and 彭祖平 and 王贤萍','中国给水排水','2019','35','19','126--132'),
  autoCZ32KL5Q: article('周静雯','中国物流与采购','2026','','7','35--36','10.16079/j.cnki.issn1671-6663.2026.07.052'),
  autoFBB6IZ3J: article('袁昊 and 苏凯凯 and 滕泽慧 and 何震 and 郭曼曼','物流工程与管理','2023','45','10','38--42','10.3969/j.issn.1674-4993.2023.10.010'),
  autoPJAMHCUR: article('万孟然 and 叶春明','复杂系统与复杂性科学','2025','22','4','118--124','10.13306/j.1672-3813.2025.04.015'),
  autoRREDGUY7: article('孟群波 and 杨雪晴','现代商业','2025','','14','20--23'),
  autoDCDU7T5V: {type:'phdthesis',fields:{school:'北京邮电大学',year:'2021',address:'北京'}},
  auto956N6HWX: {type:'mastersthesis',fields:{school:'武汉科技大学',address:'武汉'}},
  autoXHYLTXDY: thesis('曹艺飞','大连交通大学','2025','大连'),
  auto7VQWZGF4: thesis('李佳','重庆交通大学','2025','重庆'),
  autoES39V2NV: thesis('王忠阳','河南大学','2023','开封'),
  autoAWMZE5IW: thesis('刘家旭','北京交通大学','2023','北京'),
  autoT4W9BRB6: thesis('孟光华','西南交通大学','2016','成都'),
  autoJR5JJRET: thesis('潘毛妮','中国矿业大学','2021','徐州'),
  autoMXV2Q885: thesis('李海雨','中国矿业大学','2022','徐州'),
  'zotero-item-296': thesis('晁笑晨','山东财经大学','2025','济南'),
  'zotero-item-297': thesis('潘向云','中南林业科技大学','2024','长沙'),
  'zotero-item-298': thesis('李碧云','辽宁工程技术大学','2024','葫芦岛'),
  JiYuZiZhuYiLiYiDongPingJunXianDeShiJianXuLieYuCe: article('苏雅茜 and 崔超然 and 曲浩','南京大学学报(自然科学版)','2022','58','4','649--657','10.13232/j.cnki.jnju.2022.04.009'),
  ShiKongTuShenJingWangLuoZaiJiaoTongLiuYuCeYanJiuZhongDeGouJianYuYingYongZongShu2024: article('汪维泰 and 王晓强 and 李雷孝 and 陶乙豪 and 林浩','计算机工程与应用','2024','60','8','31--45','10.3778/j.issn.1002-8331.2307-0133'),
  TuShenJingWangLuoTuiJianXiTongZongShu2022: article('吴静 and 谢辉 and 姜火文','计算机科学与探索','2022','16','10','2249--2263','10.3778/j.issn.1673-9418.2203004'),
  liuOptimalPlanningElectricVehicle: article('Liu, Zhipeng and Wen, Fushuan and Ledwich, Gerard','IEEE Transactions on Power Delivery','2013','28','1','102--110'),
  sanamiDemandForecastingElectric: {type:'online',fields:{author:'Sanami, Saba and Mosalli, Hesam and Yang, Yu and Yeh, Hen-Geul and Aghdam, Amir G.',year:'2025',date:'2025-02-22',url:'https://arxiv.org/abs/2502.16365',doi:'10.48550/arXiv.2502.16365',urldate:'2026-11-16'}},
  rashidComprehensiveSurveyElectric: article('Rashid, Mamunur and Elfouly, Tarek and Chen, Nan','IEEE Open Journal of Vehicular Technology','2024','5','','1348--1373','10.1109/OJVT.2024.3457499'),
  liBilevelProgrammingModel2025b: article('Li, Jiyong and Hua, Zeyi and Liu, Chengye','Sustainable Energy, Grids and Networks','2025','41','','101619','10.1016/j.segan.2025.101619'),
  tziorvasSharedMicromobilityDemand: {type:'inproceedings',fields:{year:'2025',booktitle:'Proceedings of the Workshops of the EDBT/ICDT 2025 Joint Conference',publisher:'CEUR Workshop Proceedings',address:'Barcelona, Spain'}},
  gaibieSpatialTemporalGraphNeurala: {type:'techreport',fields:{institution:'University of Cape Town',address:'Cape Town'}},
  auto52NYRTFL: {type:'article',fields:{author:'毛亮坚 and 李直旭',journal:'北京大学学报(自然科学版)',year:'2025',date:'2025-09-18',doi:'10.13209/j.0479-8023.2025.087',url:'https://doi.org/10.13209/j.0479-8023.2025.087',urldate:'2026-11-16',entrysubtype:'online'}},
  autoAGTVTI4Q: {type:'article',fields:{author:'于冬梅 and 张梦圆 and 张一鸣',journal:'控制与决策',year:'2026',date:'2026-01-06',doi:'10.13195/j.kzyjc.2025.0547',url:'https://doi.org/10.13195/j.kzyjc.2025.0547',urldate:'2026-11-16',entrysubtype:'online'}},
  autoPW278HT5: {type:'article',fields:{author:'葛昊宇 and 方浩帆 and 宋伟轩 and 曹卫东',journal:'地理科学',year:'2026',date:'2026-05-08',doi:'10.13249/j.cnki.sgs.20241435',url:'https://doi.org/10.13249/j.cnki.sgs.20241435',urldate:'2026-11-16',entrysubtype:'online'}},
  raoMinimizingElectricityCost2010b: {type:'inproceedings',fields:{booktitle:'2010 Proceedings IEEE INFOCOM',publisher:'IEEE',year:'2010',pages:'1--9',doi:'10.1109/INFCOM.2010.5461933'}},
  DianDongQiCheChongDianZhanXuanZhiZhiNengJueCeYuYouHuaYanJiuZongShu2023: article('魏冠元 and 王冠群 and 阮观梅 and 耿娜','计算机工程与应用','2023','59','21','52--65'),
  DianDongQiCheChongDianZhanXuanZhiZhiNengJueCeYuYouHuaYanJiuZongShu2023a: article('魏冠元 and 王冠群 and 阮观梅 and 耿娜','计算机工程与应用','2023','59','21','52--65'),
  JiYuGaiJinYiChuanSuanFaDeDianDongQiCheChongDianZhanXuanZhiGuiHua2025: {type:'article',fields:{author:'沈立中 and 王丹锋 and 王贵林 and 张语轩',journal:'交通节能与环保',year:'2025',number:'6',pages:'156--160'}},
  JiYuGaiJinYiChuanSuanFaDeDianDongQiCheChongDianZhanXuanZhiGuiHua2025a: {type:'article',fields:{author:'沈立中 and 王丹锋 and 王贵林 and 张语轩',journal:'交通节能与环保',year:'2025',number:'6',pages:'156--160'}},
  LiaoPathOptimizationLowCarbon2024: {type:'article',fields:{author:'廖伊杰 and 孟芳',title:'基于NSGA-II算法的低碳多目标电动冷藏车路径优化',journal:'软件工程与应用',year:'2024',volume:'13',number:'2',pages:'208--222',doi:'10.12677/sea.2024.132022'}},
  HeResearchRetailSales2025a: {type:'article',fields:{author:'何润丫',title:'基于机器学习模型的零售销售预测与运营优化研究',journal:'电子商务评论',year:'2025',volume:'14',number:'11',pages:'520--527',doi:'10.12677/ecl.2025.14113467'}},
};

export function setField(entry, field, value) {
  if (value === undefined || value === '') return entry;
  const re = new RegExp('(^\\s*'+field+'\\s*=\\s*)\\{','im');
  const m = re.exec(entry);
  if (!m) return entry.replace(/(@\w+\{[^,]+,)/, '$1\n\t'+field+' = {'+value+'},');
  const start = m.index + m[0].length;
  let depth=1,end=start;
  for (;end<entry.length&&depth;end++) {if(entry[end]==='\\'){end++;continue;}if(entry[end]==='{')depth++;if(entry[end]==='}')depth--;}
  if(depth) throw Error('Unbalanced BibTeX field '+field);
  return entry.slice(0,start)+value+entry.slice(end-1);
}

export function correctReferences(raw) {
  return raw.replace(/^\uFEFF/,'').split(/(?=^@)/m).map(entry=>{
    const key=entry.match(/^@\w+\s*\{\s*([^,]+),/)?.[1];
    const correction=corrections[key];
    if(correction) {
      entry=entry.replace(/^@\w+/, '@'+correction.type);
      for(const [field,value] of Object.entries(correction.fields)) entry=setField(entry,field,value);
    }
    return entry;
  }).join('');
}

// Same article and same authors, verified from identical source PDFs / DOI.
export const aliases = {
  autoXJPYT3S2:'autoMS65ULNV',
  liBilevelProgrammingModel2025b:'liBilevelProgrammingModel2025',
  rashidComprehensiveSurveyElectric:'rashidComprehensiveSurveyElectric2024a',
  DianDongQiCheChongDianZhanXuanZhiZhiNengJueCeYuYouHuaYanJiuZongShu2023a:'DianDongQiCheChongDianZhanXuanZhiZhiNengJueCeYuYouHuaYanJiuZongShu2023',
  JiYuGaiJinYiChuanSuanFaDeDianDongQiCheChongDianZhanXuanZhiGuiHua2025a:'JiYuGaiJinYiChuanSuanFaDeDianDongQiCheChongDianZhanXuanZhiGuiHua2025',
  jiangGraphNeuralNetwork2022b:'jiangGraphNeuralNetwork2022',
};
export function mergeVerifiedDuplicates(raw) {
  let entries=raw.split(/(?=^@)/m);
  for(const [alias,master] of Object.entries(aliases)) {
    if(!entries.some(e=>e.startsWith('@')&&e.match(/^@\w+\{([^,]+)/)?.[1]===master))continue;
    entries=entries.filter(e=>e.match(/^@\w+\{([^,]+)/)?.[1]!==alias).map(e=>e.match(/^@\w+\{([^,]+)/)?.[1]===master?setField(e,'ids',alias):e);
  }
  return entries.join('');
}
