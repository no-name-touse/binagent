package com.binagent;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.scheduling.annotation.EnableScheduling;

@SpringBootApplication
@ConfigurationPropertiesScan
@MapperScan(basePackages = "com.binagent", annotationClass = org.apache.ibatis.annotations.Mapper.class)
@EnableScheduling
public class BinAgentApplication {

    public static void main(String[] args) {
        SpringApplication.run(BinAgentApplication.class, args);
    }
}
