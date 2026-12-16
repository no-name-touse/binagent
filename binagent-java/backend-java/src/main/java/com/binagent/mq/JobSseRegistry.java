package com.binagent.mq;

import com.binagent.chat.ChatDtos.JobView;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;

/**
 * Real-time SSE emitter registry fed by RabbitMQ worker status events.
 */
@Slf4j
@Component
public class JobSseRegistry {

    private static final Set<String> TERMINAL_STATUSES = Set.of("succeeded", "failed");
    private final Map<String, List<SseEmitter>> emitters = new ConcurrentHashMap<>();

    public SseEmitter subscribe(String jobId, JobView initialSnapshot) {
        SseEmitter emitter = new SseEmitter(180_000L);
        emitters.computeIfAbsent(jobId, k -> new CopyOnWriteArrayList<>()).add(emitter);
        Runnable cleanup = () -> remove(jobId, emitter);
        emitter.onCompletion(cleanup);
        emitter.onTimeout(cleanup);
        emitter.onError(ex -> cleanup.run());

        try {
            emitter.send(SseEmitter.event().name("job").data(initialSnapshot));
            if (TERMINAL_STATUSES.contains(initialSnapshot.status())) {
                emitter.complete();
            }
        } catch (IOException ex) {
            cleanup.run();
        }
        return emitter;
    }

    @RabbitListener(queues = "${binagent.rabbitmq.event-queue:binagent.generation.events}", autoStartup = "${binagent.rabbitmq.enabled:true}")
    public void onWorkerEvent(Map<String, Object> event) {
        String jobId = (String) event.get("job_id");
        if (jobId == null) return;
        List<SseEmitter> list = emitters.get(jobId);
        if (list == null || list.isEmpty()) return;

        String status = String.valueOf(event.getOrDefault("status", ""));
        for (SseEmitter emitter : list) {
            try {
                emitter.send(SseEmitter.event().name("job").data(event));
                if (TERMINAL_STATUSES.contains(status)) {
                    emitter.complete();
                }
            } catch (IOException ex) {
                remove(jobId, emitter);
            }
        }
    }

    private void remove(String jobId, SseEmitter emitter) {
        List<SseEmitter> list = emitters.get(jobId);
        if (list != null) {
            list.remove(emitter);
            if (list.isEmpty()) emitters.remove(jobId, list);
        }
    }
}
