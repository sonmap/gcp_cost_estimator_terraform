variable "data_dir" {
  description = "CSV configuration directory"
  type        = string
  default     = "data"
}

variable "labels" {
  description = "공통 라벨"
  type        = map(string)
  default     = {}
}
