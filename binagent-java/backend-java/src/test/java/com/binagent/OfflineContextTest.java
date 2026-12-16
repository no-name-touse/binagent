package com.binagent;

import com.binagent.chat.ChatService;
import com.binagent.chat.ChatMappers.GenerationJobMapper;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import static org.junit.jupiter.api.Assertions.*;

@SpringBootTest(properties={"spring.flyway.enabled=false","binagent.rabbitmq.enabled=false",
        "binagent.minio.enabled=false","spring.datasource.hikari.minimum-idle=0"})
class OfflineContextTest {
    @Autowired ChatService chat;
    @Autowired SqlSessionFactory factory;

    @Test void wiresServicesAndXmlWithoutInfrastructure() {
        assertNotNull(chat);
        assertTrue(factory.getConfiguration().hasStatement(
                GenerationJobMapper.class.getName()+".selectOwnedJobWithPosition"));
    }
}
