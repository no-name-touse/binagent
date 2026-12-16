package com.binagent.mq;

import com.binagent.chat.ChatEntities.OutboxEvent;
import com.binagent.chat.ChatMappers.*;
import com.binagent.config.BinAgentProperties;
import org.apache.ibatis.session.Configuration;
import org.junit.jupiter.api.Test;
import org.springframework.amqp.rabbit.connection.CorrelationData;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.amqp.core.ReturnedMessage;
import java.util.*;
import static org.mockito.Mockito.*;
import static org.junit.jupiter.api.Assertions.*;

class OutboxPublisherTest {
    @Test void attachmentSqlExpandsIds() {
        var config = new Configuration();
        config.addMapper(ChatAttachmentMapper.class);
        var sql = config.getMappedStatement(ChatAttachmentMapper.class.getName()+".selectMetadataByMessageIds")
                .getBoundSql(Map.of("messageIds", List.of("a","b")));
        assertFalse(sql.getSql().contains("foreach"));
        assertEquals(2,sql.getParameterMappings().size());
    }

    @Test void confirmed() { check(true, false); }
    @Test void nack() { check(false, false); }
    @Test void unroutable() { check(true, true); }
    private void check(boolean ack, boolean returned) {
        var mapper=mock(OutboxEventMapper.class);
        var mq=mock(RabbitTemplate.class);
        when(mapper.selectPending(1)).thenReturn(List.of(OutboxEvent.builder().id("evt")
            .payload(Map.of("job_id","job")).build()));
        doAnswer(call -> {
            CorrelationData cd=call.getArgument(3);
            if(returned) cd.setReturned(mock(ReturnedMessage.class));
            cd.getFuture().complete(new CorrelationData.Confirm(ack,null));
            return null;
        }).when(mq).convertAndSend(anyString(),anyString(),anyMap(),any(CorrelationData.class));
        boolean sent=ack && !returned;
        assertEquals(sent,new OutboxPublisher(mapper,mq,new BinAgentProperties(),null).dispatchNext());
        verify(mapper,times(sent?1:0)).markSent(eq("evt"),anyLong());
        verify(mapper,times(sent?0:1)).incrementAttempts("evt");
    }
}
