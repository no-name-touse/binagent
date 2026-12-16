package com.binagent.mq;

import com.binagent.chat.ChatEntities.OutboxEvent;
import com.binagent.chat.ChatMappers.OutboxEventMapper;
import com.binagent.config.BinAgentProperties;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.rabbit.connection.CorrelationData;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Instant;
import java.util.concurrent.TimeUnit;


@Slf4j
@Component
@RequiredArgsConstructor
@ConditionalOnProperty(name = "binagent.rabbitmq.enabled", havingValue = "true", matchIfMissing = true)
public class OutboxPublisher {

    private final OutboxEventMapper outboxMapper;
    private final RabbitTemplate rabbitTemplate;
    private final BinAgentProperties properties;

    private final org.springframework.transaction.support.TransactionTemplate tx;

    // One committed event per independent transaction. Consumers must tolerate redelivery.
    @Scheduled(fixedDelay = 250)
    public void pollPendingOutbox() {
        for (int i=0; i<50 && !Thread.currentThread().isInterrupted(); i++) {
            if (!Boolean.TRUE.equals(tx.execute(status -> dispatchNext()))) break;
        }
    }

    boolean dispatchNext() {
        var rows = outboxMapper.selectPending(1);
        if (rows.isEmpty()) return false;
        OutboxEvent row = rows.get(0);
        String id = row.getId();
        CorrelationData cd = new CorrelationData(id);
        boolean delivered = false;
        try {
            rabbitTemplate.convertAndSend(properties.getRabbitmq().getExchange(),
                    properties.getRabbitmq().getJobRoutingKey(), row.getPayload(), cd);
            delivered = cd.getFuture().get(3, TimeUnit.SECONDS).isAck() && cd.getReturned() == null;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
        } catch (Exception ex) {
            log.warn("Dispatch failed for {}", id, ex);
        }
        if (delivered) outboxMapper.markSent(id, Instant.now().getEpochSecond());
        else outboxMapper.incrementAttempts(id);
        return delivered;
    }
}
