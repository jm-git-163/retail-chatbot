package com.moa.retail.chat.web.dto;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import io.swagger.v3.oas.annotations.media.Schema;

/** chat.yaml components.schemas.ProductCard */
@Schema(name = "ProductCard")
@JsonInclude(JsonInclude.Include.NON_NULL)
@JsonIgnoreProperties(ignoreUnknown = true)
public record ProductCard(
		@JsonProperty("name") @Schema(requiredMode = Schema.RequiredMode.REQUIRED) String name,
		@JsonProperty("price") @Schema(requiredMode = Schema.RequiredMode.REQUIRED, description = "원") Integer price,
		@JsonProperty("material") String material,
		@JsonProperty("image_url") String imageUrl) {
}
