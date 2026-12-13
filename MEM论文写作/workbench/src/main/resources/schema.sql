CREATE TABLE IF NOT EXISTS wb_run (
 id CHAR(36) PRIMARY KEY,
 kind VARCHAR(32) NOT NULL,
 parent_id CHAR(36),
 status VARCHAR(16) NOT NULL,
 parameters JSON NOT NULL,
 result_dir VARCHAR(255) NOT NULL,
 exit_code INT,
 error_message VARCHAR(500),
 created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 updated_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 FOREIGN KEY (parent_id) REFERENCES wb_run(id),
 INDEX wb_run_recent (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_run_acceptance (
 run_id CHAR(36) PRIMARY KEY,
 archive_id CHAR(36) NOT NULL UNIQUE,
 reviewer VARCHAR(100) NOT NULL,
 notes VARCHAR(2000) NOT NULL,
 archive_sha256 CHAR(64) NOT NULL,
 artifact_count INT NOT NULL,
 analysis_id CHAR(36),
 created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 FOREIGN KEY (run_id) REFERENCES wb_run(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_data_version (
 id CHAR(36) PRIMARY KEY,
 label VARCHAR(100) NOT NULL,
 valid BOOLEAN NOT NULL,
 fingerprint CHAR(64),
 quality JSON NOT NULL,
 created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_batch (
 id CHAR(36) PRIMARY KEY,
 label VARCHAR(100) NOT NULL,
 created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_archive_run (
 relative_path VARCHAR(400) PRIMARY KEY,
 sha256 CHAR(64) NOT NULL,
 manifest JSON NOT NULL,
 imported_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_experiment_result (
 id CHAR(64) PRIMARY KEY,
 relative_path VARCHAR(768) NOT NULL,
 origin VARCHAR(16) NOT NULL,
 revision CHAR(64) NOT NULL,
 parameters JSON,
 manifest JSON,
 tuning_report JSON,
 rolling_summary JSON,
 imported_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 INDEX wb_result_recent (imported_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_experiment_metric (
 result_id CHAR(64) NOT NULL,
 metric_set VARCHAR(40) NOT NULL,
 table_name VARCHAR(64) NOT NULL,
 row_index INT NOT NULL,
 model VARCHAR(128),
 split_name VARCHAR(32),
 seed INT,
 window_label VARCHAR(80),
 mae DOUBLE,
 peak_mae DOUBLE,
 rmse DOUBLE,
 wape DOUBLE,
 details JSON NOT NULL,
 PRIMARY KEY (result_id, metric_set, row_index),
 FOREIGN KEY (result_id) REFERENCES wb_experiment_result(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_result_analysis (
 id CHAR(36) PRIMARY KEY,
 result_id CHAR(64) NOT NULL,
 baseline_id CHAR(64),
 report JSON NOT NULL,
 created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 FOREIGN KEY (result_id) REFERENCES wb_experiment_result(id) ON DELETE CASCADE,
 FOREIGN KEY (baseline_id) REFERENCES wb_experiment_result(id) ON DELETE CASCADE,
 INDEX wb_analysis_result (result_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_analysis_standard (
 code VARCHAR(40) PRIMARY KEY,
 name VARCHAR(100) NOT NULL,
 description VARCHAR(255) NOT NULL,
 config JSON NOT NULL,
 sort_order INT NOT NULL DEFAULT 0,
 enabled BOOLEAN NOT NULL DEFAULT TRUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO wb_analysis_standard(code,name,description,config,sort_order) VALUES
('rolling','滚动复评 · 候选对基线','按同一周和种子配对，复核调参是否稳定改善。','{"table":"weekly_metrics","groupBy":"model","pairBy":"week+seed","baseline":"baseline","metrics":["MAE","Peak_MAE"],"directions":["lower","lower"]}',10),
('weekly','逐周预测对照','按起始日期和种子比较；请填写实际基线模型及划分取值。','{"table":"weekly_metrics","groupBy":"model+split","pairBy":"start+seed","metrics":["MAE","Peak_MAE","RMSE","WAPE_pct"],"directions":["lower","lower","lower","lower"]}',20),
('pooled','预测汇总指标','按模型和训练、验证或测试划分展示指标。','{"table":"all","groupBy":"model+split","metrics":["MAE","Peak_MAE","RMSE","WAPE_pct"],"directions":["lower","lower","lower","lower"]}',30),
('learning','训练学习曲线','按模型和轮次汇总种子结果。','{"table":"learning_curves","groupBy":"model+epoch","metrics":["MAE","Peak_MAE","batch_train_loss"],"directions":["lower","lower","lower"]}',40),
('tuning','调参训练记录','查看调参过程中各模型和轮次的误差。','{"table":"tuning","groupBy":"model+epoch","metrics":["MAE","Peak_MAE"],"directions":["lower","lower"]}',50),
('fusion','融合权重验证','按预测段和候选融合比例查看验证误差。','{"table":"validation_grid","groupBy":"model+first_lead+last_lead+wma_share","metrics":["val_MAE"],"directions":["lower"]}',60),
('publication','发布周电量','查看分区预测周电量；方向不代表越高越准确。','{"table":"weekly_totals","groupBy":"tazid","metrics":["graph_gru","phase_fusion","same_hour_wma"],"directions":["higher","higher","higher"]}',70),
('siting','选址情景对照','按情景比较共同需求口径下的覆盖、距离和成本。','{"table":"comparison","groupBy":"run","metrics":["common_coverage","common_distance_km","cost"],"directions":["higher","lower","lower"]}',80),
('ranking','选址方案排行','按预测模型和排名查看候选方案指标。','{"table":"plan_ranking","groupBy":"model+rank","metrics":["coverage","distance_km","cost"],"directions":["higher","lower","lower"]}',90),
('preferences','TOPSIS 偏好对照','按模型、偏好和排名查看覆盖、距离、成本，不跨方案集比较 TOPSIS 分数。','{"table":"topsis_preferences","groupBy":"model+profile+rank","metrics":["coverage","distance_km","cost"],"directions":["higher","lower","lower"]}',100)
AS seeded
ON DUPLICATE KEY UPDATE
 description=IF(BINARY wb_analysis_standard.name IN ('æ»šåŠ¨å¤�è¯„ Â· å€™é€‰å¯¹åŸºçº¿','é€�å‘¨é¢„æµ‹å¯¹ç…§','é¢„æµ‹æ±‡æ€»æŒ‡æ ‡','è®­ç»ƒå­¦ä¹ æ›²çº¿','è°ƒå�‚è®­ç»ƒè®°å½•','èž�å�ˆæ�ƒé‡�éªŒè¯�','å�‘å¸ƒå‘¨ç”µé‡�','é€‰å�€æƒ…æ™¯å¯¹ç…§','é€‰å�€æ–¹æ¡ˆæŽ’è¡Œ','TOPSIS å��å¥½å¯¹ç…§'),seeded.description,wb_analysis_standard.description),
 name=IF(BINARY wb_analysis_standard.name IN ('æ»šåŠ¨å¤�è¯„ Â· å€™é€‰å¯¹åŸºçº¿','é€�å‘¨é¢„æµ‹å¯¹ç…§','é¢„æµ‹æ±‡æ€»æŒ‡æ ‡','è®­ç»ƒå­¦ä¹ æ›²çº¿','è°ƒå�‚è®­ç»ƒè®°å½•','èž�å�ˆæ�ƒé‡�éªŒè¯�','å�‘å¸ƒå‘¨ç”µé‡�','é€‰å�€æƒ…æ™¯å¯¹ç…§','é€‰å�€æ–¹æ¡ˆæŽ’è¡Œ','TOPSIS å��å¥½å¯¹ç…§'),seeded.name,wb_analysis_standard.name);

CREATE TABLE IF NOT EXISTS wb_analysis_template (
 id CHAR(36) PRIMARY KEY,
 name VARCHAR(100) NOT NULL,
 config JSON NOT NULL,
 created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

UPDATE wb_analysis_template SET name='滚动复评通用模板'
WHERE id='4e28ad7c-1d37-425d-a2eb-3481b70ce4c1' AND name='????????';

CREATE TABLE IF NOT EXISTS wb_analysis_template_run (
 template_id CHAR(36) NOT NULL,
 result_id CHAR(64) NOT NULL,
 analysis_id CHAR(36),
 status VARCHAR(16) NOT NULL,
 created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 PRIMARY KEY(template_id, result_id),
 FOREIGN KEY (template_id) REFERENCES wb_analysis_template(id) ON DELETE CASCADE,
 FOREIGN KEY (result_id) REFERENCES wb_experiment_result(id) ON DELETE CASCADE,
 FOREIGN KEY (analysis_id) REFERENCES wb_result_analysis(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_dataset (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 label VARCHAR(160) NOT NULL,
 sha256 CHAR(64) NOT NULL UNIQUE,
 imported_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS wb_zone_charge_hour (
 dataset_id BIGINT UNSIGNED NOT NULL,
 observed_at DATETIME NOT NULL,
 zone_id INT UNSIGNED NOT NULL,
 charge_kwh DECIMAL(20,8),
 PRIMARY KEY(dataset_id, observed_at, zone_id),
 INDEX wb_charge_zone (dataset_id, zone_id, observed_at),
 FOREIGN KEY (dataset_id) REFERENCES wb_dataset(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
