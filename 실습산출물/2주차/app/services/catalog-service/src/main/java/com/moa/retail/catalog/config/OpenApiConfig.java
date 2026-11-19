package com.moa.retail.catalog.config;

import java.util.List;

import com.moa.retail.catalog.web.RequestIdFilter;
import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.info.Info;
import io.swagger.v3.oas.models.media.StringSchema;
import io.swagger.v3.oas.models.parameters.HeaderParameter;
import io.swagger.v3.oas.models.servers.Server;
import org.springdoc.core.customizers.OperationCustomizer;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** /v3/api-docs 메타 — 계약 P3_설계/api/catalog.yaml 과 같게 둔다(W1-P4-02 통합 대조). */
@Configuration(proxyBeanMethods = false)
public class OpenApiConfig {

	@Bean
	OpenAPI catalogOpenApi() {
		return new OpenAPI()
			.info(new Info().title("catalog-service API")
				.version("0.1.0")
				.description("상품·카테고리·프로모션·매장·정책 문서 메타 읽기 전용 API. 외부 경로 /api/catalog/**(api-gateway, GET만)."))
			.servers(List.of(new Server().url("/").description("같은 출처 — 로컬 k3d Ingress → api-gateway")));
	}

	/** 모든 operation 에 선택 헤더 X-Request-Id(계약 components.parameters.RequestId)를 붙인다. */
	@Bean
	OperationCustomizer requestIdHeader() {
		return (operation, handlerMethod) -> {
			boolean present = operation.getParameters() != null && operation.getParameters()
				.stream()
				.anyMatch((p) -> RequestIdFilter.HEADER.equals(p.getName()) && "header".equals(p.getIn()));
			if (!present) {
				operation.addParametersItem(
						new HeaderParameter().name(RequestIdFilter.HEADER).required(false).schema(new StringSchema()));
			}
			return operation;
		};
	}

}
