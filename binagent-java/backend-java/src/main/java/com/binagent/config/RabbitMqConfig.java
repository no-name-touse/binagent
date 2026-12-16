package com.binagent.config;

import lombok.RequiredArgsConstructor;
import org.springframework.amqp.core.*;
import org.springframework.amqp.support.converter.Jackson2JsonMessageConverter;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
@RequiredArgsConstructor
@ConditionalOnProperty(name = "binagent.rabbitmq.enabled", havingValue = "true", matchIfMissing = true)
public class RabbitMqConfig {

    private final BinAgentProperties properties;

    @Bean
    public DirectExchange generationExchange() {
        return ExchangeBuilder.directExchange(properties.getRabbitmq().getExchange()).durable(true).build();
    }

    @Bean
    public Queue generationJobQueue() {
        return QueueBuilder.durable(properties.getRabbitmq().getJobQueue()).build();
    }

    @Bean
    public Binding generationJobBinding(Queue generationJobQueue, DirectExchange generationExchange) {
        return BindingBuilder.bind(generationJobQueue)
                .to(generationExchange)
                .with(properties.getRabbitmq().getJobRoutingKey());
    }

    @Bean
    public Queue generationEventQueue() {
        return QueueBuilder.durable(properties.getRabbitmq().getEventQueue()).build();
    }

    @Bean
    public Binding generationEventBinding(Queue generationEventQueue, DirectExchange generationExchange) {
        return BindingBuilder.bind(generationEventQueue)
                .to(generationExchange)
                .with(properties.getRabbitmq().getEventRoutingKey());
    }

    @Bean
    public Jackson2JsonMessageConverter jackson2JsonMessageConverter() {
        return new Jackson2JsonMessageConverter();
    }
}
