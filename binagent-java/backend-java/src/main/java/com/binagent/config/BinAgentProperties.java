package com.binagent.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;

import java.util.List;

@Data
@ConfigurationProperties(prefix = "binagent")
public class BinAgentProperties {
    private String environment = "development";
    private String secretKey = "";
    private List<String> allowedOrigins = List.of("http://127.0.0.1:5173", "http://localhost:5173");
    private String cookieName = "binagent_session";
    private boolean cookieSecure = false;
    private long sessionSeconds = 604800;
    private String mailMode = "outbox";
    private String outboxDir = ".local/outbox";

    private RateLimit rateLimit = new RateLimit();
    private Generation generation = new Generation();
    private DeepSeek deepseek = new DeepSeek();
    private Minio minio = new Minio();
    private RabbitMq rabbitmq = new RabbitMq();

    @Data
    public static class RateLimit {
        private boolean enabled = true;
        private int maxRequests = 5;
        private int windowSeconds = 60;
    }

    @Data
    public static class Generation {
        private boolean enabled = true;
        private boolean paused = false;
        private int maxPendingPerUser = 3;
        private boolean promptPeEnabled = true;
        private boolean contextEnabled = true;
        private boolean intentAnalysisEnabled = false;
        private boolean watermarkEnabled = true;
        private boolean fastModeAvailable = true;
    }

    @Data
    public static class DeepSeek {
        private String apiKey = "";
        private String model = "deepseek-flash";
        private int timeoutSeconds = 30;
    }

    @Data
    public static class Minio {
        private boolean enabled = false;
        private String endpoint = "http://127.0.0.1:9000";
        private String accessKey = "minioadmin";
        private String secretKey = "minioadmin";
        private String bucket = "binagent-attachments";
    }

    @Data
    public static class RabbitMq {
        private boolean enabled = true;
        private String exchange = "binagent.generation";
        private String jobQueue = "binagent.generation.jobs";
        private String jobRoutingKey = "job.created";
        private String eventQueue = "binagent.generation.events";
        private String eventRoutingKey = "job.event";
    }
}
