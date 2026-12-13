package local.mem;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.apache.ibatis.annotations.*;
import org.mybatis.spring.SqlSessionFactoryBean;
import org.mybatis.spring.mapper.MapperFactoryBean;
import org.apache.ibatis.session.SqlSessionFactory;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import javax.sql.DataSource;
import java.util.*;

@SpringBootApplication
public class Workbench implements WebMvcConfigurer {
    @Override public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new HandlerInterceptor() {
            @Override public boolean preHandle(HttpServletRequest req, HttpServletResponse res, Object handler) throws java.io.IOException {
                String host = req.getHeader("Host"), origin = req.getHeader("Origin");
                if (host == null || !host.matches("(?i)(localhost|127\\.0\\.0\\.1)(:\\d{1,5})?") ||
                    (origin != null && !origin.equalsIgnoreCase("http://" + host))) {
                    res.sendError(403); return false;
                }
                return true;
            }
        });
    }
    public static void main(String[] args) { SpringApplication.run(Workbench.class, args); }
    @Bean SqlSessionFactory factory(DataSource source) throws Exception {
        var bean = new SqlSessionFactoryBean(); bean.setDataSource(source); return bean.getObject();
    }
    @Bean MapperFactoryBean<Runs> runs(SqlSessionFactory factory) {
        var bean = new MapperFactoryBean<>(Runs.class); bean.setSqlSessionFactory(factory); return bean;
    }
}

interface Runs {
    @Insert("INSERT INTO wb_run(id,kind,parent_id,status,parameters,result_dir) VALUES(#{id},#{kind},#{parent},'QUEUED',#{params},#{dir})")
    void insert(@Param("id") String id, @Param("kind") String kind, @Param("parent") String parent,
                @Param("params") String params, @Param("dir") String dir);
    @Select("SELECT id,kind,parent_id,status,parameters,result_dir,exit_code,error_message,created_at FROM wb_run ORDER BY created_at DESC LIMIT 100")
    List<Map<String,Object>> recent();
    @Select("SELECT id,kind,parent_id,status,parameters,result_dir,exit_code,error_message,created_at FROM wb_run WHERE JSON_UNQUOTE(JSON_EXTRACT(parameters,'$.batchId'))=#{id} ORDER BY created_at DESC LIMIT 100")
    List<Map<String,Object>> inBatch(String id);
    @Select("SELECT status,COUNT(*) AS total FROM wb_run WHERE JSON_UNQUOTE(JSON_EXTRACT(parameters,'$.batchId'))=#{id} GROUP BY status")
    List<Map<String,Object>> batchCounts(String id);
    @Select("SELECT id,kind,parent_id,status,parameters,result_dir,exit_code,error_message,created_at FROM wb_run WHERE id=#{id}")
    Map<String,Object> get(String id);
    @Select("SELECT id,kind,status,created_at FROM wb_run WHERE parent_id=#{id} ORDER BY created_at DESC LIMIT 100")
    List<Map<String,Object>> children(String id);
    @Update("UPDATE wb_run SET status='CANCELLED',error_message='已取消' WHERE id=#{id} AND status IN ('QUEUED','RUNNING')")
    int cancel(String id);
    @Update("UPDATE wb_run SET status=#{state}, exit_code=#{code}, error_message=#{error} WHERE id=#{id} AND status <> 'CANCELLED'")
    void state(@Param("id") String id, @Param("state") String state, @Param("code") Integer code, @Param("error") String error);
    @Select("SELECT relative_path,sha256,imported_at FROM wb_archive_run ORDER BY relative_path LIMIT 200")
    List<Map<String,Object>> archives();
    @Select("SELECT id,label,sha256,imported_at FROM wb_dataset ORDER BY imported_at DESC LIMIT 100")
    List<Map<String,Object>> datasets();
    @Update("UPDATE wb_run SET status='INTERRUPTED',error_message='Service restarted' WHERE status IN ('QUEUED','RUNNING')")
    void interruptPending();
}
