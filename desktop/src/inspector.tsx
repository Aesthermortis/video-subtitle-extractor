import { useId } from "react";
import type { ReactNode } from "react";
import type { Options, RangedOption, Settings } from "./engine";
import type { Translate } from "./localization";
import { Select } from "./select";

type Props = {
  settings: Settings;
  options: Options;
  hasRegion?: boolean;
  disabled?: boolean;
  outputDirectory?: ReactNode;
  t: Translate;
  onChange: <Key extends keyof Options>(key: Key, value: Options[Key]) => void;
};

function OptionRow({ label, help, children }: {
  label: string;
  help: string;
  children: (props: { id: string; "aria-describedby": string }) => ReactNode;
}) {
  const id = useId();
  const description = id + "-help";
  return (
    <div className="setting-row">
      <div>
        <label htmlFor={id}>{label}</label>
        <p className="field-help" id={description}>{help}</p>
      </div>
      <div className="setting-control">{children({ id, "aria-describedby": description })}</div>
    </div>
  );
}

function NumericOption({ option, range, value, t, onChange }: {
  option: RangedOption;
  range: Settings["ranges"][RangedOption];
  value: number;
  t: Translate;
  onChange: Props["onChange"];
}) {
  return (
    <OptionRow label={t(option)} help={t(`help.${option}`)}>
      {(props) => <input {...props} type="number" min={range[0]} max={range[1]}
        key={value} defaultValue={value} onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            event.currentTarget.blur();
          }
        }} onBlur={(event) => {
          const input = event.currentTarget;
          const next = input.valueAsNumber;
          if (!Number.isInteger(next) || !input.validity.valid) {
            input.value = String(value);
          } else if (next !== value) {
            onChange(option, next);
          }
        }} />}
    </OptionRow>
  );
}

export function ExtractionOptions({ settings, options, hasRegion, disabled, outputDirectory, t, onChange }: Props) {
  function numberOption(option: RangedOption) {
    return <NumericOption option={option} range={settings.ranges[option]} value={options[option]} t={t} onChange={onChange} />;
  }

  return (
    <fieldset className="extraction-options" disabled={disabled}>
      <legend className="visually-hidden">{t("extraction")}</legend>
      <fieldset className="extraction-group">
        <legend>{t("recognitionGroup")}</legend>
        <OptionRow label={t("subtitleLanguage")} help={t("help.subtitleLanguage")}>
          {(props) => <Select {...props} value={options.language}
            onChange={(event) => onChange("language", event.currentTarget.value)}>
            {settings.languages.map((id) => <option key={id} value={id}>{t(`language.${id}`)}</option>)}
          </Select>}
        </OptionRow>
        <OptionRow label={t("mode")} help={t("help.mode")}>
          {(props) => <Select {...props} value={options.mode}
            onChange={(event) => onChange("mode", event.currentTarget.value as Options["mode"])}>
            {settings.modes.map((mode) => <option key={mode} value={mode}>{t(`mode.${mode}`)}</option>)}
          </Select>}
        </OptionRow>
        <OptionRow label={t("device")} help={t("help.device")}>
          {(props) => <Select {...props} value={String(options.hardware_acceleration)}
            onChange={(event) => onChange("hardware_acceleration", event.currentTarget.value === "true")}>
            <option value="true">{t("accelerated")}</option>
            <option value="false">{t("cpu")}</option>
          </Select>}
        </OptionRow>
        {numberOption("drop_score")}
        {numberOption("threshold_text_similarity")}
      </fieldset>
      <fieldset className="extraction-group">
        <legend>{t("samplingGroup")}</legend>
        {numberOption("extract_frequency")}
        {!hasRegion && (
          <OptionRow label={t("samplingArea")} help={t("help.samplingArea")}>
            {(props) => <Select {...props} value={options.subtitle_area}
              onChange={(event) => onChange("subtitle_area", Number(event.currentTarget.value))}>
              <option value={2}>{t("fullFrame")}</option>
              <option value={0}>{t("lowerHalf")}</option>
              <option value={1}>{t("upperHalf")}</option>
            </Select>}
          </OptionRow>
        )}
        {numberOption("subtitle_area_deviation_rate")}
      </fieldset>
      <fieldset className="extraction-group">
        <legend>VideoSubFinder</legend>
        <OptionRow label={t("decoder")} help={t("help.decoder")}>
          {(props) => <Select {...props} value={options.video_sub_finder_decoder}
            onChange={(event) => onChange("video_sub_finder_decoder", event.currentTarget.value)}>
            {settings.decoders.map((decoder) => <option key={decoder}>{decoder}</option>)}
          </Select>}
        </OptionRow>
        {numberOption("video_sub_finder_cpu_cores")}
        <OptionRow label={t("omitEmpty")} help={t("help.omitEmpty")}>
          {(props) => <input {...props} type="checkbox" className="switch" role="switch" checked={options.delete_empty_timestamp}
            onChange={(event) => onChange("delete_empty_timestamp", event.currentTarget.checked)} />}
        </OptionRow>
      </fieldset>
      <fieldset className="extraction-group">
        <legend>{t("postProcessingGroup")}</legend>
        <OptionRow label={t("wordSegmentation")} help={t("help.wordSegmentation")}>
          {(props) => <input {...props} type="checkbox" className="switch" role="switch" checked={options.word_segmentation}
            onChange={(event) => onChange("word_segmentation", event.currentTarget.checked)} />}
        </OptionRow>
      </fieldset>
      <fieldset className="extraction-group">
        <legend>{t("outputGroup")}</legend>
        <OptionRow label={t("generateTxt")} help={t("help.output")}>
          {(props) => <input {...props} type="checkbox" className="switch" role="switch" checked={options.generate_txt}
            onChange={(event) => onChange("generate_txt", event.currentTarget.checked)} />}
        </OptionRow>
        {outputDirectory}
      </fieldset>
    </fieldset>
  );
}
