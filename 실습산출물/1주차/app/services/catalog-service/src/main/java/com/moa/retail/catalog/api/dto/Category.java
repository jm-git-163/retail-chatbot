package com.moa.retail.catalog.api.dto;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** 계약 Category. parent_id 는 nullable 이고 null 이어도 키를 내보낸다. */
@Schema(name = "Category")
public record Category(
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String id,
		@Schema(requiredMode = Schema.RequiredMode.REQUIRED) String name,
		@Schema(nullable = true) @JsonProperty("parent_id") @JsonInclude(JsonInclude.Include.ALWAYS) String parentId) {
}
